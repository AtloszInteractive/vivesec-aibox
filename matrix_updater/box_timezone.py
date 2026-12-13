"""The box's time zone from an administration page (AI26): the root side on the Spark host.

    python3 box_timezone.py request    act on the zone an administration page asked for
    python3 box_timezone.py publish    write the zone state (and the zones the host knows) to every page
    python3 box_timezone.py status     print the state

The boxes are installed in one place and shipped to customers elsewhere, so the
zone set at installation (MATRIX_TIMEZONE, spark_install.py --timezone) is only
where the box starts. An administrator of any instance confirms or changes the
zone on its page; the adapter only writes ADAPTER_UPDATES_DIR/timezone-request.json
({zone, by, at}) and a systemd path unit runs `request` (independent of
MATRIX_UPDATE, like the virus definitions).

The request comes from the adapter container and is hostile: it is taken
without following links and at most updater.REQUEST_MAX bytes; the zone must
be one `timedatectl list-timezones` names and a TZif file inside
/usr/share/zoneinfo; nothing else of it is used. Then

  - the zone goes into matrix.conf (MATRIX_TIMEZONE, the one source of truth:
    a later installation or update keeps it), and
  - spark_install.py --only core of the installed kit sets the host
    (timedatectl) and recreates every instance's containers with the new TZ.
    When that fails, the previous matrix.conf comes back and core runs again.

Asking for the zone the box already runs in only records the confirmation. The
box counts as set once an administrator confirmed the zone matrix.conf holds;
an installation that brings another zone undoes that. The updater's lock is
held: no zone changes while a release is installed. The state goes to
timezone-state.json in every instance's folder: one zone per machine, every
page shows the same.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import updater
from updater import MAIN_INSTANCE, REQUEST_USER, SharedFolder, UpdateError

REQUEST = "timezone-request.json"
STATE = "timezone-state.json"
CONF_KEY = "MATRIX_TIMEZONE"
ZONEINFO = Path("/usr/share/zoneinfo")
ETC = Path("/etc")
# As spark_install.py checks MATRIX_TIMEZONE: Area/Location names, no dots (no "..").
ZONE = re.compile(r"^[A-Za-z][A-Za-z0-9_+-]*(?:/[A-Za-z0-9_+-]+){0,2}$")
ZONE_MAX = 64
ZONES_MAX = 1000


def zone_form(name):
    return isinstance(name, str) and len(name) <= ZONE_MAX and bool(ZONE.match(name)) \
        and not name.startswith(("posix/", "right/"))


class System:
    """What the host does; replaced in the tests."""

    def __init__(self, settings, zoneinfo=ZONEINFO, etc=ETC):
        self.settings = settings
        self.zoneinfo = Path(zoneinfo)
        self.etc = Path(etc)

    def zones(self):
        """The zones timedatectl accepts, or None when it cannot tell."""
        try:
            result = subprocess.run(["timedatectl", "list-timezones", "--no-pager"], capture_output=True, text=True,
                                    timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if result.returncode:
            return None
        names = [line.strip() for line in result.stdout.splitlines() if zone_form(line.strip())]
        return names[:ZONES_MAX] or None

    def zone_file(self, name):
        """Whether the zone database has `name` as a real zone file (TZif), inside the database."""
        base = os.path.realpath(str(self.zoneinfo))
        target = os.path.realpath(str(self.zoneinfo / name))
        if not target.startswith(base + os.sep) or not os.path.isfile(target):
            return False
        try:
            with open(target, "rb") as handle:
                return handle.read(4) == b"TZif"
        except OSError:
            return False

    def host_zone(self):
        """The host's zone as spark_install.host_timezone reads it (/etc/localtime first), or None."""
        names = []
        target = os.path.realpath(str(self.etc / "localtime")).replace(os.sep, "/")
        if "/zoneinfo/" in target:
            name = target.split("/zoneinfo/", 1)[1]
            names.append(name.split("/", 1)[1] if name.startswith(("posix/", "right/")) else name)
        try:
            names.append((self.etc / "timezone").read_text(encoding="utf-8").strip())
        except (OSError, UnicodeDecodeError):
            pass
        for name in names:
            if zone_form(name):
                return name
        return None

    def apply(self):
        """The installed kit's core phase: the host zone and every instance's containers. 0 when it worked."""
        installer = self.settings.kit_dir / "src" / "scripts" / "spark" / "spark_install.py"
        host = updater.Host(self.settings.state_dir / "timezone-apply.log")
        return host.run(["python3", installer, "--only", "core"])


def valid_zone(name, system, zones):
    if not zone_form(name):
        return False
    if zones is not None and name not in zones:
        return False
    return system.zone_file(name)


def set_conf_value(text, key, value):
    """matrix.conf with `key=value`: its first line set, any further one removed, else added at the end.
    Comments and every other line stay as they are."""
    pattern = re.compile(r"^\s*%s\s*=" % re.escape(key))
    lines, done = [], False
    for line in text.splitlines(keepends=True):
        if pattern.match(line):
            if not done:
                lines.append("%s=%s\n" % (key, value))
                done = True
            continue
        lines.append(line)
    if not done:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        lines.append("# Set on the administration page (the box's time zone).\n%s=%s\n" % (key, value))
    return "".join(lines)


def write_conf(path, text):
    """Replace matrix.conf at once, with its owner and mode."""
    path = Path(path)
    try:
        info = os.stat(path)
        mode, owner = info.st_mode & 0o777, (info.st_uid, info.st_gid)
    except FileNotFoundError:
        mode, owner = 0o600, None
    temp = path.with_name("." + path.name + ".timezone.tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
    if owner and hasattr(os, "chown"):
        os.chown(temp, *owner)
    os.chmod(temp, mode)
    os.replace(temp, path)


def read_conf(path):
    try:
        return Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def parse_request(raw):
    try:
        request = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        request = None
    request = request if isinstance(request, dict) else {}
    zone, by = request.get("zone"), request.get("by")
    return {"zone": zone if zone_form(zone) else None,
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


def state_path(settings):
    return settings.state_dir / STATE


def read_state(settings):
    try:
        state = json.loads(state_path(settings).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    return state if isinstance(state, dict) else {}


def public_state(state, conf_zone, host_zone, zones):
    confirmed = state.get("confirmed") if isinstance(state.get("confirmed"), dict) else {}
    is_confirmed = bool(conf_zone) and confirmed.get("zone") == conf_zone and host_zone == conf_zone
    out = {"format": 1, "zone": conf_zone or host_zone, "conf_zone": conf_zone or None, "host_zone": host_zone,
           "confirmed": is_confirmed, "confirmed_by": confirmed.get("by") if is_confirmed else None,
           "confirmed_at": confirmed.get("at") if is_confirmed else None, "zones": zones or []}
    for key in ("status", "requested", "by", "instance", "at", "finished_at", "error", "restarted"):
        out[key] = state.get(key)
    return out


def save_state(settings, state, conf_path, system, zones=None):
    """The private state, and what every page shows."""
    updater.write_json(state_path(settings), state, 0o600)
    conf_zone = updater.parse_conf(read_conf(conf_path)).get(CONF_KEY, "").strip()
    public = public_state(state, conf_zone, system.host_zone(), zones if zones is not None else system.zones())
    for name, folder in settings.share_dirs():
        try:
            with SharedFolder(folder) as shared:
                shared.write(STATE, public)
        except (OSError, UpdateError) as e:
            print("timezone: the state was not written for %s: %s" % (name, e), file=sys.stderr)
    return public


def handle_request(settings, system, conf_path=updater.CONF_FILE):
    with updater.locked(settings, wait=False) as acquired:
        return _handle_request(settings, system, conf_path, acquired)


def _handle_request(settings, system, conf_path, acquired):
    state = read_state(settings)
    zones = system.zones()
    requests, problems = take_requests(settings)
    if not requests:
        if problems:
            state.update({"status": "failed", "error": "unreadable_request", "finished_at": updater.utcnow()})
            print("timezone: %s" % "; ".join(problems)[:300], file=sys.stderr)
        return save_state(settings, state, conf_path, system, zones)
    _, instance, raw = requests[0]
    for _, name, _ in requests[1:]:
        print("timezone: the request of %s was dropped (the one of %s came first)" % (name, instance), flush=True)
    request = parse_request(raw)
    zone = request["zone"]
    state.update({"status": "running", "requested": zone, "by": request["by"], "instance": instance,
                  "at": updater.utcnow(), "finished_at": None, "error": None, "restarted": False})

    def finish(status, error=None, **extra):
        state.update(extra, status=status, error=error, finished_at=updater.utcnow())
        print("timezone: %s %s %s" % (zone, status, error or ""), flush=True)
        return save_state(settings, state, conf_path, system, zones)

    if not acquired:
        # An installation runs (it recreates the containers itself): the page may ask again.
        return finish("failed", "busy")
    if request["by"] is None:
        # The adapter always names the administrator; a confirmation needs one.
        return finish("failed", "unknown_request")
    if zone is None or not valid_zone(zone, system, zones):
        return finish("failed", "unknown_zone")
    before = read_conf(conf_path)
    conf_zone = updater.parse_conf(before).get(CONF_KEY, "").strip()
    confirm = {"zone": zone, "by": request["by"], "instance": instance, "at": updater.utcnow()}
    if conf_zone in ("", zone) and system.host_zone() == zone:
        # Without MATRIX_TIMEZONE the containers already run in the host's zone: record it, no restart.
        if not conf_zone:
            try:
                write_conf(conf_path, set_conf_value(before, CONF_KEY, zone))
            except OSError as e:
                print("timezone: matrix.conf not written: %s" % e, file=sys.stderr)
                return finish("failed", "apply_failed")
        return finish("applied", confirmed=confirm)
    save_state(settings, state, conf_path, system, zones)
    try:
        write_conf(conf_path, set_conf_value(before, CONF_KEY, zone))
    except OSError as e:
        print("timezone: matrix.conf not written: %s" % e, file=sys.stderr)
        return finish("failed", "apply_failed")
    if system.apply():
        try:
            write_conf(conf_path, before)
        except OSError as e:
            print("timezone: the previous matrix.conf was not restored: %s" % e, file=sys.stderr)
        # Back to the zone the containers had (best effort; the log says what happened).
        system.apply()
        return finish("failed", "apply_failed", restarted=True)
    return finish("applied", confirmed=confirm, restarted=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description="The box's time zone from an administration page")
    parser.add_argument("command", choices=("request", "publish", "status"))
    args = parser.parse_args(argv)
    values = updater.parse_conf(read_conf(updater.CONF_FILE))
    settings = updater.Settings(values)
    if args.command != "status" and os.geteuid() != 0:
        print("run as root", file=sys.stderr)
        return 1
    system = System(settings)
    if args.command == "request":
        state = handle_request(settings, system)
    elif args.command == "publish":
        state = save_state(settings, read_state(settings), updater.CONF_FILE, system)
    else:
        conf_zone = values.get(CONF_KEY, "").strip()
        state = dict(public_state(read_state(settings), conf_zone, system.host_zone(), None), zones=None)
    print(json.dumps(state, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
