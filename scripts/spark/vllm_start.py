#!/usr/bin/env python3
"""Start and supervise the vLLM pair in deterministic memory-allocation order."""
import argparse
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

try:
    import fcntl
except ImportError:
    fcntl = None

EMBED = "vivesec-vllm-embed"
LLM = "vivesec-vllm-llm"
LOCK = "/run/vivesec-matrix-vllm-start.lock"
WATCH_MISSES = 6


class StartError(Exception):
    pass


def docker(*args):
    try:
        return subprocess.run(("docker",) + args, capture_output=True, text=True, timeout=45)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise StartError("docker %s: %s" % (args[0], exc)) from exc


def state(name):
    result = docker("inspect", "-f", "{{.State.Running}} {{.RestartCount}}", name)
    fields = result.stdout.strip().split()
    if result.returncode or len(fields) != 2 or not fields[1].isdigit():
        raise StartError("cannot inspect %s" % name)
    return fields[0] == "true", int(fields[1])


def logs(name):
    try:
        result = docker("logs", "--tail", "30", name)
        return (result.stdout + result.stderr)[-2000:]
    except StartError:
        return ""


def healthy(port):
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/health" % port, timeout=3) as response:
            return response.status == 200
    except (OSError, urllib.error.URLError):
        return False


def wait_ready(name, port, seconds):
    deadline = time.monotonic() + seconds
    running, initial_restarts = state(name)
    if not running:
        raise StartError("%s stopped while starting\n%s" % (name, logs(name)))
    while True:
        running, restarts = state(name)
        if not running or restarts != initial_restarts:
            raise StartError("%s stopped or restarted while starting\n%s" % (name, logs(name)))
        if healthy(port):
            return
        if time.monotonic() >= deadline:
            raise StartError("%s readiness timed out\n%s" % (name, logs(name)))
        time.sleep(2)


def start(name):
    result = docker("start", name)
    if result.returncode:
        raise StartError("cannot start %s: %s\n%s" % (name, result.stderr[-1000:], logs(name)))


def reconcile(embed_port, llm_port, wait):
    """Embedding allocation must finish before generation allocation."""
    embed_running, _ = state(EMBED)
    llm_running, _ = state(LLM)
    if embed_running and llm_running:
        wait_ready(EMBED, embed_port, wait)
        wait_ready(LLM, llm_port, wait)
        return
    if not embed_running:
        if llm_running:
            result = docker("stop", "-t", "30", LLM)
            if result.returncode:
                raise StartError("cannot stop %s before restarting embeddings" % LLM)
            llm_running = False
        start(EMBED)
    wait_ready(EMBED, embed_port, wait)
    if not llm_running:
        start(LLM)
    wait_ready(LLM, llm_port, wait)


def watch():
    initial = {name: state(name)[1] for name in (EMBED, LLM)}
    unanswered = 0
    while True:
        try:
            states = {name: state(name) for name in (EMBED, LLM)}
            unanswered = 0
        except StartError:
            # A busy Docker daemon may miss an answer; that is no reason to stop two working models.
            unanswered += 1
            if unanswered >= WATCH_MISSES:
                raise
            states = {}
        for name, (running, restarts) in states.items():
            if not running or restarts != initial[name]:
                raise StartError("%s exited or restarted\n%s" % (name, logs(name)))
        time.sleep(5)


def stop_pair():
    for name in (LLM, EMBED):
        try:
            docker("stop", "-t", "30", name)
        except StartError:
            pass


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="readiness only, for diagnostics")
    parser.add_argument("--embed-port", type=int, required=True)
    parser.add_argument("--llm-port", type=int, required=True)
    parser.add_argument("--wait", type=int, default=600)
    args = parser.parse_args(argv)
    if fcntl is None or not 1 <= args.embed_port <= 65535 or not 1 <= args.llm_port <= 65535 or args.wait < 1:
        print("invalid vLLM start configuration", file=sys.stderr)
        return 1
    try:
        with open(LOCK, "a", encoding="utf-8") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise StartError("another vLLM supervisor holds the lock") from exc
            try:
                reconcile(args.embed_port, args.llm_port, args.wait)
                if not args.once:
                    watch()
            except BaseException:
                stop_pair()
                raise
    except (OSError, StartError) as exc:
        print("vLLM start failed: %s" % exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
