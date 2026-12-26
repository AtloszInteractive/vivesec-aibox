#!/usr/bin/env python3
"""Loopback-only ingress to a Docker network-none container.

The child handling a connection enters only the container's network namespace;
it never gives the container a route, interface, host socket, or host namespace.
"""
import ctypes
import json
import os
import re
import select
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

CONTAINER = "vivesec-video"
CONTAINER_PORT = 8087
MAX_CHILDREN = 64
NOBODY = 65534
BUFFER = 65536
INSTALLED_KIT = Path("/opt/vivesec-matrix-kit")
PROXY_PATH = Path("/opt/vivesec-matrix/video-proxy.py")
UNIT = "vivesec-matrix-video-proxy.service"
UNIT_PATH = Path("/etc/systemd/system") / UNIT
DROPIN = Path("/etc/systemd/system") / (UNIT + ".d") / "vivesec-matrix-vault.conf"


def obsolete_kit(kit=INSTALLED_KIT):
    """Only a complete installed kit can trigger cleanup, not the gap during an atomic swap."""
    try:
        info = json.loads((kit / "KIT.json").read_text(encoding="utf-8"))
        installer = kit / "src/scripts/spark/spark_install.py"
        if not isinstance(info, dict) or not installer.is_file():
            return False
        return not (kit / "src/scripts/spark/video_proxy.py").is_file()
    except (OSError, ValueError):
        return False


def schedule_cleanup():
    # A transient unit has its own cgroup: stopping the proxy cannot kill cleanup halfway through.
    return subprocess.run(
        ["systemd-run", "--no-block", "--collect", "--unit=vivesec-video-rollback-cleanup",
         "/usr/bin/python3", "-S", "-B", str(PROXY_PATH), "cleanup"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
    ).returncode == 0


def cleanup():
    """Idempotent rollback cleanup; no image, data, key, or firewall is deleted."""
    import fcntl
    lock = os.open("/run/vivesec-video-cleanup.lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        docker = subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"],
                                capture_output=True, text=True, timeout=30)
        if docker.returncode:
            raise RuntimeError("Docker is not available; video cleanup was not completed")
        listing = subprocess.run(["docker", "ps", "-a", "--filter", "name=vivesec-video-prev-",
                                  "--format", "{{.Names}}"], capture_output=True, text=True,
                                 timeout=30, check=True)
        parked = sorted(name for name in listing.stdout.splitlines()
                        if re.fullmatch(r"vivesec-video-prev-[0-9]{8}-[0-9]{6}", name))
        for name in [CONTAINER] + parked:
            inspect = subprocess.run(["docker", "container", "inspect", "-f", "{{.State.Running}}", name],
                                     capture_output=True, text=True, timeout=30)
            if inspect.returncode == 0:
                if inspect.stdout.strip() == "true":
                    subprocess.run(["docker", "stop", "-t", "30", name], check=True, timeout=60)
                subprocess.run(["docker", "rm", name], check=True, timeout=30)
            elif "no such" not in inspect.stderr.lower():
                raise RuntimeError("could not inspect video container; cleanup was not completed")
        subprocess.run(["systemctl", "stop", UNIT], check=False, timeout=60)
        active = subprocess.run(["systemctl", "is-active", "--quiet", UNIT], check=False, timeout=30)
        if active.returncode == 0:
            raise RuntimeError("video ingress could not be stopped")
        enabled = subprocess.run(["systemctl", "is-enabled", "--quiet", UNIT], check=False, timeout=30)
        if enabled.returncode == 0:
            subprocess.run(["systemctl", "disable", UNIT], check=True, timeout=30)
        UNIT_PATH.unlink(missing_ok=True)
        DROPIN.unlink(missing_ok=True)
        try:
            DROPIN.parent.rmdir()
        except OSError:
            pass
        subprocess.run(["systemctl", "daemon-reload"], check=True, timeout=30)
        PROXY_PATH.unlink(missing_ok=True)
        print("VIDEO_CLEANUP_OK: video data and keys retained")
    finally:
        os.close(lock)


def wait_for_rollback_cleanup():
    while True:
        try:
            if not schedule_cleanup():
                print("video rollback cleanup could not be scheduled; retrying", file=sys.stderr, flush=True)
        except OSError as exc:
            print("video rollback cleanup scheduling failed: %s" % type(exc).__name__,
                  file=sys.stderr, flush=True)
        time.sleep(10)


def container_pid(container=CONTAINER):
    result = subprocess.run(
        ["docker", "inspect", "-f", "{{.State.Pid}}", container],
        capture_output=True, text=True, timeout=5, check=True,
    )
    pid = int(result.stdout.strip())
    if pid <= 1:
        raise ValueError("video container is not running")
    return pid


def drop_privileges():
    """The relay needs no rights once it is inside the container's network namespace."""
    os.setgroups([])
    os.setresgid(NOBODY, NOBODY, NOBODY)
    os.setresuid(NOBODY, NOBODY, NOBODY)


def connect_container(container=CONTAINER):
    pid = container_pid(container)
    fd = os.open("/proc/%d/ns/net" % pid, os.O_RDONLY)
    try:
        target = os.fstat(fd)
        host = os.stat("/proc/1/ns/net")
        if (target.st_dev, target.st_ino) == (host.st_dev, host.st_ino) or container_pid(container) != pid:
            raise RuntimeError("video network namespace changed or is the host namespace")
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.setns(fd, 0) != 0:
            raise OSError(ctypes.get_errno(), "setns failed")
    finally:
        os.close(fd)
    drop_privileges()
    return socket.create_connection(("127.0.0.1", CONTAINER_PORT), timeout=10)


def relay(client, upstream):
    """Bidirectional bounded buffering, including TCP half-closes."""
    peers = {client: upstream, upstream: client}
    pending = {client: bytearray(), upstream: bytearray()}
    reading = {client, upstream}
    writing = {client, upstream}
    for sock in peers:
        sock.setblocking(False)
    while reading or any(pending.values()):
        readers = [s for s in reading if len(pending[peers[s]]) < BUFFER]
        writers = [s for s in writing if pending[s]]
        ready_read, ready_write, _ = select.select(readers, writers, [], 7200)
        if not ready_read and not ready_write:
            break
        for sock in ready_read:
            try:
                data = sock.recv(BUFFER - len(pending[peers[sock]]))
            except OSError:
                data = b""
            if data:
                pending[peers[sock]].extend(data)
            else:
                reading.discard(sock)
        for sock in ready_write:
            try:
                sent = sock.send(pending[sock])
                del pending[sock][:sent]
            except OSError:
                # The peer may refuse an upload early. Stop sending to it, but
                # still deliver any response already read in the other direction.
                pending[sock].clear()
                writing.discard(sock)
                reading.discard(peers[sock])
        for sock in list(writing):
            if peers[sock] not in reading and not pending[sock]:
                try:
                    sock.shutdown(socket.SHUT_WR)
                except OSError:
                    pass
                writing.discard(sock)


def serve(port, container=CONTAINER, watch=True):
    if watch and obsolete_kit():
        wait_for_rollback_cleanup()
    children = set()
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", port))
    listener.listen(64)
    listener.settimeout(1)
    try:
        while True:
            if watch and obsolete_kit():
                listener.close()
                wait_for_rollback_cleanup()
            for pid in list(children):
                try:
                    reaped, _ = os.waitpid(pid, os.WNOHANG)
                    if reaped:
                        children.discard(pid)
                except ChildProcessError:
                    children.discard(pid)
            try:
                client, _ = listener.accept()
            except socket.timeout:
                continue
            if len(children) >= MAX_CHILDREN:
                client.close()
                continue
            pid = os.fork()
            if pid:
                children.add(pid)
                client.close()
                continue
            listener.close()
            try:
                with client, connect_container(container) as upstream:
                    relay(client, upstream)
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                print("video proxy connection failed: %s" % type(exc).__name__, file=sys.stderr, flush=True)
            os._exit(0)
    finally:
        listener.close()
        for pid in children:
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass


if __name__ == "__main__":
    if sys.argv[1:] == ["cleanup"]:
        try:
            cleanup()
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            sys.exit("VIDEO_CLEANUP_FAILED: %s" % exc)
        sys.exit(0)
    args = sys.argv[1:]
    if not args or not args[0].isdigit() or not 1024 <= int(args[0]) <= 65535:
        sys.exit("usage: video_proxy.py PORT [--test-container e71-v4-NAME] | cleanup")
    if len(args) == 1:
        serve(int(args[0]))
    elif len(args) == 3 and args[1] == "--test-container" and re.fullmatch(r"e71-v4-[a-z0-9][a-z0-9-]{0,40}", args[2]):
        serve(int(args[0]), args[2], watch=False)
    else:
        sys.exit("test container name must start with e71-v4-")
