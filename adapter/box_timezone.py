"""The box's time zone from the administration page (AI26): the adapter's side.

The zone belongs to the host: matrix_updater/box_timezone.py (root, a systemd
path unit) checks the zone, writes it into matrix.conf (MATRIX_TIMEZONE), sets
the host and recreates every instance's containers with the new TZ, and writes
its state to ADAPTER_UPDATES_DIR/timezone-state.json. Here an administrator
only asks for a zone (ADAPTER_UPDATES_DIR/timezone-request.json); asking for
the zone the box already runs in confirms it. One zone per machine: every
instance's page shows and sets the same.

The state file comes from another process: only known fields of known types
reach the page. Without it (no ADAPTER_UPDATES_DIR, a Jetson, an older kit) the
page shows the zone the adapter runs in and cannot change it.
"""
import json
import os
import re
import threading
import time

REQUEST = "timezone-request.json"
STATE = "timezone-state.json"
ZONE = re.compile(r"^[A-Za-z][A-Za-z0-9_+-]*(?:/[A-Za-z0-9_+-]+){0,2}$")
ZONE_MAX = 64
ZONES_MAX = 1000
STATE_MAX = 1 << 17
STUCK_SECONDS = 120
STATUSES = ("running", "applied", "failed")
ERRORS = ("busy", "unknown_zone", "unknown_request", "unreadable_request", "apply_failed")


class ZoneRefused(Exception):
    def __init__(self, code, status=409):
        super().__init__(code)
        self.code = code
        self.status = status


def zone_name(value):
    return value if isinstance(value, str) and len(value) <= ZONE_MAX and ZONE.match(value) \
        and not value.startswith(("posix/", "right/")) else None


def _text(value, limit=64):
    return value[:limit] if isinstance(value, str) else None


def clean_state(raw):
    """The host's state, reduced to what the page shows."""
    raw = raw if isinstance(raw, dict) else {}
    zones = raw.get("zones") if isinstance(raw.get("zones"), list) else []
    error = raw.get("error")
    return {
        "zone": zone_name(raw.get("zone")), "conf_zone": zone_name(raw.get("conf_zone")),
        "host_zone": zone_name(raw.get("host_zone")), "confirmed": raw.get("confirmed") is True,
        "confirmed_by": _text(raw.get("confirmed_by")), "confirmed_at": _text(raw.get("confirmed_at"), 40),
        "status": raw.get("status") if raw.get("status") in STATUSES else None,
        "requested": zone_name(raw.get("requested")), "by": _text(raw.get("by")),
        "instance": _text(raw.get("instance"), 16), "at": _text(raw.get("at"), 40),
        "finished_at": _text(raw.get("finished_at"), 40),
        "error": error if error in ERRORS else (None if error is None else "apply_failed"),
        "restarted": raw.get("restarted") is True,
        "zones": [name for name in zones[:ZONES_MAX] if zone_name(name)],
    }


class ZoneChannel:
    def __init__(self, directory, running_zone=None, clock=time.time):
        self.directory = directory
        self.running_zone = running_zone
        self.clock = clock
        self.lock = threading.Lock()

    @classmethod
    def from_env(cls, running_zone=None, env=None):
        env = os.environ if env is None else env
        return cls((env.get("ADAPTER_UPDATES_DIR") or "").strip() or None, running_zone)

    def _path(self, name):
        return os.path.join(self.directory, name)

    def _host(self):
        if not self.directory:
            return None
        try:
            with open(self._path(STATE), "r", encoding="utf-8") as handle:
                raw = json.loads(handle.read(STATE_MAX))
        except (OSError, ValueError):
            return None
        return clean_state(raw)

    def _pending(self):
        try:
            with open(self._path(REQUEST), "r", encoding="utf-8") as handle:
                pending = json.loads(handle.read(4096))
            at = pending.get("at") if isinstance(pending, dict) and isinstance(pending.get("at"), int) else None
            if at is None:
                at = os.stat(self._path(REQUEST)).st_mtime
        except (OSError, ValueError):
            return None
        age = self.clock() - at
        return {"since_seconds": int(max(0, age)), "stuck": age > STUCK_SECONDS,
                "zone": zone_name(pending.get("zone")) if isinstance(pending, dict) else None}

    def summary(self):
        """What the overview and the warning dot need (no zone list)."""
        host = self._host()
        if host is None:
            return {"available": False, "zone": self.running_zone, "running_zone": self.running_zone,
                    "confirmed": False}
        out = {key: value for key, value in host.items() if key != "zones"}
        out.update(available=True, zone=host["zone"] or self.running_zone, running_zone=self.running_zone,
                   pending=self._pending())
        return out

    def view(self):
        """The summary and the zones the host accepts, for the setting."""
        host = self._host()
        out = self.summary()
        out["zones"] = host["zones"] if host else []
        return out

    def request(self, zone, by):
        """Hand the zone to the host (a confirmation when the box already runs in it)."""
        with self.lock:
            host = self._host()
            if host is None:
                raise ZoneRefused("timezone_unavailable", 404)
            zone = zone_name(zone)
            if zone is None or (host["zones"] and zone not in host["zones"]):
                raise ZoneRefused("unknown_zone", 400)
            if self._pending():
                raise ZoneRefused("request_pending")
            if host["status"] == "running":
                raise ZoneRefused("running")
            body = {"zone": zone, "by": by, "at": int(self.clock())}
            temp = self._path(".timezone-request.json.tmp")
            with open(temp, "w", encoding="utf-8") as handle:
                handle.write(json.dumps(body))
            os.replace(temp, self._path(REQUEST))
            return body
