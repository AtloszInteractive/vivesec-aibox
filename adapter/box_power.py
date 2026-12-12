"""Shutting the box down from the administration page (E70): the adapter's side.

The adapter runs in a container without rights over the machine. The host side
(matrix_updater/power.py, root, systemd units the installer sets up) shares a
folder with every instance's adapter (ADAPTER_POWER_DIR, /data/power):

  host.json     the host writes it every minute: uptime, load, memory, disks,
                GPU, the encrypted volume, our containers and units
  state.json    the host writes it: the shutdown under way (draining: waiting
                for the jobs of every instance; stopping: the machine goes
                down) and how long the last one took
  request.json  the adapter writes it for an administrator: poweroff or reboot
                (wait for the jobs, or now); while draining also cancel or now
  jobs.json     the adapter writes it while draining: its running and queued
                heavy jobs, so the host knows when every instance is idle

One machine runs every instance: the administrator of any of them may shut it
down, and every instance's page shows the same shutdown. A shutdown by the power
button (it waits for the jobs too) or from a shell shows up the same way
(state.json source: page, button or system).

Everything the host wrote is read as untrusted: only known fields of known
types reach the web UI. Every record carries the kernel's boot id (a container
reads the host's): a shutdown of an earlier boot is history, never a reason to
refuse jobs, and the host ignores a request written before a restart.

  ADAPTER_POWER_DIR   default empty: no host side on this box (a Jetson); the page says so
"""
import json
import os
import re
import time

ACTIONS = ("poweroff", "reboot")
MODES = ("wait", "now")
PHASES = ("idle", "refused", "draining", "stopping", "cancelled", "failed")
# The `error` of a job a shutdown or restart of the box cut (the UI words them).
INTERRUPT_CODES = {"reboot": "box_restart", "poweroff": "box_shutdown"}
# Shown by the page; the host's own reason codes beyond these become "other".
REASONS = ("update_running", "power_off", "jobs_done", "timeout", "now", "cancelled", "stale_request",
           "failed", "system")
# Who started it: an administration page, the power button, or the machine itself (a shell, logind).
SOURCES = ("page", "button", "system")
# The host writes host.json every minute; older than this, the host side is not running.
HOST_STALE_SECONDS = 180
# A request the host has not picked up after this long is reported as stuck.
STUCK_SECONDS = 60
BOOT_ID_FILE = "/proc/sys/kernel/random/boot_id"
BOOT_ID = re.compile(r"^[0-9a-f-]{32,36}$")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.@:-]{0,127}$")
INSTANCE = re.compile(r"^[a-z][a-z0-9]{1,15}$")
UPDATE_BUSY = ("installing", "rolling_back")


class PowerRefused(Exception):
    def __init__(self, code, status=409):
        super().__init__(code)
        self.code = code
        self.status = status


def read_boot_id(path=BOOT_ID_FILE):
    try:
        with open(path, "r", encoding="ascii") as handle:
            value = handle.read(64).strip()
    except (OSError, UnicodeDecodeError):
        return ""
    return value if BOOT_ID.match(value) else ""


def _int(value, low=0, high=1 << 62):
    return value if isinstance(value, int) and not isinstance(value, bool) and low <= value <= high else None


def _num(value, low=-1000.0, high=1e15):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if low <= value <= high else None


def _text(value, limit=64):
    return value[:limit] if isinstance(value, str) else None


def _name(value):
    return value if isinstance(value, str) and NAME.match(value) else None


def _word(value, allowed):
    return value if value in allowed else None


def _flag(value):
    return value is True


def _list(value, limit):
    return value[:limit] if isinstance(value, list) else []


def clean_host(raw):
    """host.json, reduced to what the page shows."""
    raw = raw if isinstance(raw, dict) else {}
    memory = raw.get("memory") if isinstance(raw.get("memory"), dict) else {}
    gpu = raw.get("gpu") if isinstance(raw.get("gpu"), dict) else None
    vault = raw.get("vault") if isinstance(raw.get("vault"), dict) else {}
    load = [_num(value, 0, 1e6) for value in _list(raw.get("load"), 3)]
    out = {
        "at": _int(raw.get("at")), "boot_id": raw.get("boot_id") if isinstance(raw.get("boot_id"), str)
        and BOOT_ID.match(raw["boot_id"]) else None,
        "booted_at": _int(raw.get("booted_at")), "uptime_seconds": _int(raw.get("uptime_seconds")),
        "load": load if len(load) == 3 and None not in load else None, "cpus": _int(raw.get("cpus"), 1, 4096),
        "cpu_temp_c": _num(raw.get("cpu_temp_c"), -50, 200),
        "memory": {"total": _int(memory.get("total")), "available": _int(memory.get("available"))},
        "disks": [], "gpu": None,
        "vault": {"configured": _flag(vault.get("configured")), "open": _flag(vault.get("open"))},
        "containers": [], "units": [],
        "enabled": _flag(raw.get("enabled")), "update_busy": _flag(raw.get("update_busy")),
        "drain_minutes": _int(raw.get("drain_minutes"), 1, 1440), "button": _flag(raw.get("button")),
    }
    for disk in _list(raw.get("disks"), 8):
        if isinstance(disk, dict) and disk.get("name") in ("system", "data", "models"):
            out["disks"].append({"name": disk["name"], "total": _int(disk.get("total")),
                                 "free": _int(disk.get("free"))})
    if gpu is not None:
        out["gpu"] = {"name": _text(gpu.get("name")), "util": _num(gpu.get("util"), 0, 100),
                      "temp_c": _num(gpu.get("temp_c"), -50, 200), "power_w": _num(gpu.get("power_w"), 0, 10000)}
    for item in _list(raw.get("containers"), 64):
        if isinstance(item, dict) and _name(item.get("name")):
            out["containers"].append({
                "name": item["name"],
                "state": _word(item.get("state"), ("created", "running", "restarting", "paused", "exited",
                                                   "removing", "dead")) or "unknown",
                "health": _word(item.get("health"), ("healthy", "unhealthy", "starting"))})
    for item in _list(raw.get("units"), 64):
        if isinstance(item, dict) and _name(item.get("name")):
            out["units"].append({
                "name": item["name"],
                "active": _word(item.get("active"), ("active", "inactive", "failed", "activating",
                                                     "deactivating", "reloading")) or "unknown",
                "sub": _text(item.get("sub"), 24)})
    return out


def clean_state(raw, boot_id):
    """state.json, reduced to what the page shows. A shutdown of an earlier boot is over."""
    raw = raw if isinstance(raw, dict) else {}
    phase = _word(raw.get("phase"), PHASES) or "idle"
    same_boot = bool(boot_id) and raw.get("boot_id") == boot_id
    if phase in ("draining", "stopping") and not same_boot:
        phase = "idle"
    out = {"phase": phase, "action": _word(raw.get("action"), ACTIONS), "mode": _word(raw.get("mode"), MODES),
           "by": _name(raw.get("by")), "instance": raw.get("instance") if isinstance(raw.get("instance"), str)
           and INSTANCE.match(raw["instance"]) else None,
           "at": _int(raw.get("at")), "requested_at": _int(raw.get("requested_at")),
           "deadline": _int(raw.get("deadline")),
           "source": _word(raw.get("source"), SOURCES) or "page",
           "update_busy": phase == "draining" and _flag(raw.get("update_busy")),
           "reason": (_word(raw.get("reason"), REASONS) or "other") if raw.get("reason") else None,
           "error": _text(raw.get("error"), 300), "instances": [], "last": None}
    if phase == "idle":
        out.update({"action": None, "mode": None, "by": None, "instance": None, "requested_at": None,
                    "deadline": None, "reason": None, "error": None})
    for item in _list(raw.get("instances"), 16) if phase == "draining" else []:
        if isinstance(item, dict) and isinstance(item.get("name"), str) and INSTANCE.match(item["name"]):
            out["instances"].append({"name": item["name"], "running": _int(item.get("running"), 0, 100000),
                                     "queued": _int(item.get("queued"), 0, 100000),
                                     "reported": _flag(item.get("reported"))})
    last = raw.get("last")
    if isinstance(last, dict) and _word(last.get("action"), ACTIONS):
        out["last"] = {"action": last["action"], "by": _name(last.get("by")),
                       "source": _word(last.get("source"), SOURCES) or "page",
                       "issued_at": _int(last.get("issued_at")), "booted_at": _int(last.get("booted_at")),
                       "services_stopped_seconds": _int(last.get("services_stopped_seconds"), 0, 86400)}
    return out


class PowerChannel:
    def __init__(self, directory, clock=time.time, boot_id=read_boot_id):
        self.directory = directory
        self.clock = clock
        self._boot_id = boot_id

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        directory = (env.get("ADAPTER_POWER_DIR") or "").strip()
        return cls(directory or None)

    @property
    def enabled(self):
        return bool(self.directory)

    def boot_id(self):
        return self._boot_id() if callable(self._boot_id) else self._boot_id

    def _path(self, name):
        return os.path.join(self.directory, name)

    def _read(self, name, limit=1 << 18):
        try:
            with open(self._path(name), "r", encoding="utf-8") as handle:
                return json.loads(handle.read(limit))
        except (OSError, ValueError):
            return None

    def _write(self, name, data):
        temp = self._path(".%s.tmp" % name)
        with open(temp, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(data))
        os.replace(temp, self._path(name))

    def host(self):
        """(the host's status or None, whether it is current)."""
        raw = self._read("host.json")
        if not isinstance(raw, dict):
            return None, False
        host = clean_host(raw)
        current = (host["at"] is not None and 0 <= self.clock() - host["at"] <= HOST_STALE_SECONDS
                   and host["boot_id"] == (self.boot_id() or None))
        return host, current

    def state(self):
        return clean_state(self._read("state.json"), self.boot_id())

    def pending(self):
        raw = self._read("request.json", 4096)
        if raw is None and not os.path.exists(self._path("request.json")):
            return None
        at = raw.get("at") if isinstance(raw, dict) and _int(raw.get("at")) is not None else None
        if at is None:
            try:
                at = os.stat(self._path("request.json")).st_mtime
            except OSError:
                return None
        age = self.clock() - at
        return {"action": _word(raw.get("action") if isinstance(raw, dict) else None, ACTIONS + ("cancel", "now")),
                "since_seconds": int(max(0, age)), "stuck": age > STUCK_SECONDS}

    def draining(self):
        """Whether a shutdown of this boot is under way: new heavy jobs are refused."""
        return self.enabled and self.state()["phase"] in ("draining", "stopping")

    def stopping_code(self):
        """The reason code for jobs cut now, while the host stops the services of this
        boot (INTERRUPT_CODES), else None."""
        if not self.enabled:
            return None
        state = self.state()
        return INTERRUPT_CODES.get(state["action"]) if state["phase"] == "stopping" else None

    def interrupt_cause(self, job):
        """Why a job found unfinished at the adapter's start was cut: the shutdown or
        restart the box carried out (the state of the boot before, or its `last`
        record once the host reset it), else None."""
        if not self.enabled:
            return None
        raw = self._read("state.json")
        raw = raw if isinstance(raw, dict) else {}
        phase = _word(raw.get("phase"), PHASES)
        if phase == "stopping" or (phase == "draining" and raw.get("boot_id") != self.boot_id()):
            return INTERRUPT_CODES.get(_word(raw.get("action"), ACTIONS))
        last = clean_state(raw, self.boot_id())["last"]
        created = (job or {}).get("created")
        if last and last["issued_at"] is not None and isinstance(created, (int, float)) \
                and created <= last["issued_at"]:
            return INTERRUPT_CODES.get(last["action"])
        return None

    def report_jobs(self, running, queued):
        self._write("jobs.json", {"running": int(running), "queued": int(queued), "at": int(self.clock()),
                                  "boot_id": self.boot_id()})

    def request(self, action, by, mode=None, update_state=None):
        """Hand an administrator's choice to the host; refused unless the state allows it."""
        if not self.enabled:
            raise PowerRefused("power_unavailable", 404)
        if action not in ACTIONS + ("cancel", "now"):
            raise PowerRefused("unknown_action", 400)
        if action in ACTIONS and mode not in MODES:
            raise PowerRefused("unknown_mode", 400)
        host, current = self.host()
        if not current:
            raise PowerRefused("host_unavailable", 503)
        if not host["enabled"]:
            raise PowerRefused("power_off")
        if self.pending():
            raise PowerRefused("request_pending")
        phase = self.state()["phase"]
        if action in ACTIONS:
            if phase in ("draining", "stopping"):
                raise PowerRefused("already_shutting_down")
            update = update_state or {}
            if host["update_busy"] or update.get("status") in UPDATE_BUSY or update.get("pending"):
                raise PowerRefused("update_running")
        elif phase != "draining":
            raise PowerRefused("not_draining")
        body = {"action": action, "by": by, "at": int(self.clock()), "boot_id": self.boot_id()}
        if action in ACTIONS:
            body["mode"] = mode
        self._write("request.json", body)
        return body

    def view(self, update_state=None):
        """What the administration page shows."""
        host, current = self.host()
        return {"host": host, "host_current": current, "power": self.state(), "pending": self.pending(),
                "update_busy": bool(update_state and (update_state.get("status") in UPDATE_BUSY
                                                      or update_state.get("pending")))}
