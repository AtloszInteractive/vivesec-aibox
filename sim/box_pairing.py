"""Pairing and mutual-TLS side of the ViVeSecBox simulator.

The real ViVeSecBox pairs with an AIBox once: it fetches the box's CSR over
plain HTTP (`GET /api/v1/init/prepare`), signs it with its own CA and commits
the server certificate, its CA and a storage key (`POST /api/v1/init/commit`).
From then on it talks to the AIBox over mutual TLS only: index sync, the ws-fs
file channel, the UI. This module plays that box with a dev CA kept in a local
folder (`--pki`, default `sim/pki`, git-ignored):

    python sim/box_pairing.py pair --aibox http://HOST:8188
    python sim/box_pairing.py e2e --aibox http://HOST:8188 --tls https://HOST:8189 \
        [--matrix https://HOST:7476] [--drive finance]

`e2e` pairs when needed, then checks that the plain port refuses a network peer
everything but pairing, that the TLS port refuses a client without the box
certificate, syncs one drive over mutual TLS, serves the ws-fs channel, reads a
file and saves a generated one through it, and (with --matrix) that the Matrix
tunnel front accepts the same box certificate. Prints PASS/FAIL per check and
exits non-zero on any failure.

Needs the openssl CLI (PATH, or the Git-for-Windows bundle). Stdlib otherwise.
"""
import argparse
import base64
import ipaddress
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import vivesecbox_sim as box  # noqa: E402
import wsfs_box  # noqa: E402

DEFAULT_PKI = os.path.join(HERE, "pki")
SERVER_NAME = "local.aibox.vivesecbox.com"  # adapter/provision.py HOSTNAME
DAYS = "825"


class PairingError(Exception):
    pass


def find_openssl():
    found = shutil.which("openssl")
    if found:
        return found
    for candidate in (r"C:\Program Files\Git\usr\bin\openssl.exe",
                      r"C:\Program Files\Git\mingw64\bin\openssl.exe"):
        if os.path.exists(candidate):
            return candidate
    raise PairingError("openssl CLI not found")


def _openssl(*args):
    p = subprocess.run([find_openssl()] + list(args), stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE)
    if p.returncode != 0:
        raise PairingError("openssl %s failed: %s"
                           % (args[0], p.stderr.decode("utf-8", "replace").strip()))


def _paths(pki):
    return {name: os.path.join(pki, name) for name in
            ("ca.key", "ca.crt", "client.key", "client.crt", "storage.key")}


def ensure_pki(pki):
    """The box's dev CA, its client certificate and storage key; created once,
    so a later run keeps talking to an AIBox paired earlier."""
    p = _paths(pki)
    os.makedirs(pki, exist_ok=True)
    if not os.path.isfile(p["ca.crt"]):
        _openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes",
                 "-keyout", p["ca.key"], "-out", p["ca.crt"],
                 "-subj", "/CN=ViVeSecBox simulator CA/O=ViVeTech/C=HU",
                 "-days", DAYS)
    if not os.path.isfile(p["client.crt"]):
        csr = os.path.join(pki, "client.csr")
        _openssl("req", "-new", "-newkey", "rsa:2048", "-nodes",
                 "-keyout", p["client.key"], "-out", csr,
                 "-subj", "/CN=vivesecbox-sim")
        _openssl("x509", "-req", "-in", csr, "-CA", p["ca.crt"],
                 "-CAkey", p["ca.key"], "-CAcreateserial",
                 "-out", p["client.crt"], "-days", DAYS)
        os.remove(csr)
    if not os.path.isfile(p["storage.key"]):
        with open(p["storage.key"], "w") as f:
            f.write(base64.b16encode(os.urandom(32)).decode("ascii").lower())
    if os.name == "posix":
        for name in ("ca.key", "client.key", "storage.key"):
            os.chmod(p[name], 0o600)
    return p


def sign_server_csr(pki, csr_pem):
    p = _paths(pki)
    csr = os.path.join(pki, "server.csr")
    crt = os.path.join(pki, "server.crt")
    ext = os.path.join(pki, "server.ext")
    with open(csr, "w") as f:
        f.write(csr_pem)
    with open(ext, "w") as f:
        f.write("subjectAltName=DNS:%s\n" % SERVER_NAME)
    try:
        _openssl("x509", "-req", "-in", csr, "-CA", p["ca.crt"],
                 "-CAkey", p["ca.key"], "-CAcreateserial", "-out", crt,
                 "-days", DAYS, "-extfile", ext)
        with open(crt) as f:
            return f.read()
    finally:
        for path in (csr, ext):
            if os.path.exists(path):
                os.remove(path)


def client_context(pki, with_certificate=True):
    """TLS context of the paired box: trusts only its own CA (the AIBox server
    certificate it signed) and presents its client certificate. The server
    name is the fixed pairing name, not the address it is reached on."""
    p = _paths(pki)
    if not os.path.isfile(p["ca.crt"]):
        raise PairingError("%s has no pairing CA: run `pair` first" % pki)
    ctx = ssl.create_default_context(cafile=p["ca.crt"])
    ctx.check_hostname = False
    if with_certificate:
        ctx.load_cert_chain(p["client.crt"], p["client.key"])
    return ctx


def request(url, method="GET", body=None, headers=None, context=None, timeout=60):
    """-> (status, bytes); HTTP errors are a status, not an exception."""
    data = None
    req_headers = dict(headers or {})
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, method=method, headers=req_headers)
    kwargs = {"timeout": timeout}
    if url.startswith("https:"):
        kwargs["context"] = context
    try:
        with urllib.request.urlopen(req, **kwargs) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def pair(aibox, pki):
    """prepare -> sign -> commit over the plain port. -> 'paired' | 'already'."""
    p = ensure_pki(pki)
    status, raw = request(aibox.rstrip("/") + "/api/v1/init/prepare")
    if status == 400 and b"already initialized" in raw:
        return "already"
    if status != 200:
        raise PairingError("prepare: HTTP %d %s" % (status, raw[:200]))
    csr = json.loads(raw.decode("utf-8")).get("server_req") or ""
    if "CERTIFICATE REQUEST" not in csr:
        raise PairingError("prepare returned no CSR")
    with open(p["ca.crt"]) as f:
        ca = f.read()
    with open(p["client.crt"]) as f:
        client = f.read()
    with open(p["storage.key"]) as f:
        storage_key = f.read().strip()
    status, raw = request(aibox.rstrip("/") + "/api/v1/init/commit", "POST",
                          {"server_crt": sign_server_csr(pki, csr), "ca_crt": ca,
                           "client_crt": client, "storage_key": storage_key})
    reply = json.loads(raw.decode("utf-8") or "{}") if raw else {}
    if status != 200 or reply.get("status") != "ok":
        raise PairingError("commit: HTTP %d %s" % (status, raw[:200]))
    return "paired"


def _is_loopback(url):
    host = urllib.parse.urlsplit(url).hostname or ""
    try:
        return ipaddress.ip_address(socket.gethostbyname(host)).is_loopback
    except (OSError, ValueError):
        return False


class Checks(object):
    def __init__(self):
        self.failed = 0

    def __call__(self, name, ok, detail=""):
        print("%s %s%s" % ("PASS" if ok else "FAIL", name,
                           (" (%s)" % detail) if detail != "" else ""))
        if not ok:
            self.failed += 1
        return ok


def _refused_without_certificate(url, pki, refusal=()):
    """True when the TLS endpoint does not answer a client without the box
    certificate (TLS 1.3 reports it on the first read, not the handshake).
    nginx (the Matrix front) completes the handshake and answers 400 instead:
    pass it in `refusal`."""
    try:
        status, _ = request(url, context=client_context(pki, False), timeout=10)
    except (ssl.SSLError, OSError, urllib.error.URLError):
        return True, "refused"
    return status in refusal, status


def _start_channel(tls, pki):
    sock, reader = wsfs_box.connect(tls, context=client_context(pki))
    sim = wsfs_box.BoxSim(sock, reader, "", None, 20.0)
    thread = threading.Thread(target=_serve_quietly, args=(sim,), daemon=True)
    thread.start()
    return sock, thread


def _serve_quietly(sim):
    try:
        sim.serve()
    except (wsfs_box.wsfs.ChannelError, OSError, ValueError):
        pass


def _wait_read(tls, ctx, hdrs, vpath, seconds=15):
    """The adapter registers the channel a moment after the upgrade."""
    deadline = time.time() + seconds
    while True:
        status, raw = request(tls + "/api/v1/ui/file", "POST", {"path": vpath},
                              hdrs, ctx)
        if status != 503 or time.time() > deadline:
            return status, raw
        time.sleep(0.5)


def e2e(args):
    check = Checks()
    tls = args.tls.rstrip("/")
    try:
        state = pair(args.aibox, args.pki)
    except (PairingError, OSError, urllib.error.URLError) as e:
        check("pair over %s" % args.aibox, False, e)
        return 1
    check("pair over %s" % args.aibox, True, state)
    ctx = client_context(args.pki)
    box.SSL_CONTEXT = ctx

    drives = [args.drive] if args.drive else box.list_drives()
    if not drives:
        check("a drive under %s" % box.DRIVES_ROOT, False)
        return 1
    drive = drives[0]
    hdrs = box.headers_for(drive, args.user)

    if _is_loopback(args.aibox):
        print("SKIP plain-port guard: %s is loopback, which the adapter trusts; "
              "use the LAN address to check it" % args.aibox)
    else:
        status, _ = request(args.aibox.rstrip("/") + "/api/v1/ui/scope", headers=hdrs)
        check("plain port refuses a network peer outside pairing", status == 403, status)
    ok, detail = _refused_without_certificate(tls + "/api/v1/status", args.pki)
    check("TLS port refuses a client without the box certificate", ok, detail)
    try:
        status, _ = request(tls + "/api/v1/ui/scope", headers=hdrs, context=ctx)
    except (ssl.SSLError, OSError, urllib.error.URLError) as e:
        check("TLS port accepts the box certificate", False,
              "%s (paired with another CA? delete the pairing on the AIBox)" % e)
        return 1
    check("TLS port accepts the box certificate", status == 200, status)

    try:
        result = box.sync_drive(tls, drive, args.user, verbose=False)
        check("sync drive '%s' over mutual TLS" % drive, True,
              "%(pushed)d pushed, %(skipped)d skipped" % result)
    except (OSError, urllib.error.URLError, ValueError) as e:
        check("sync drive '%s' over mutual TLS" % drive, False, e)

    files = [(v, lp) for (k, v, lp) in box.walk_drive(drive) if k == "file"]
    sock = thread = None
    try:
        sock, thread = _start_channel(tls, args.pki)
        check("ws-fs channel over mutual TLS", True)
    except (OSError, RuntimeError) as e:
        check("ws-fs channel over mutual TLS", False, e)
    if sock is not None and files:
        vpath, local = files[0]
        with open(local, "rb") as f:
            expected = f.read()
        status, raw = _wait_read(tls, ctx, hdrs, vpath)
        check("read %s through ws-fs" % vpath, status == 200 and raw == expected,
              "%d, %d bytes" % (status, len(raw)))
        name = "p2-e2e-%s.md" % time.strftime("%Y%m%d%H%M%S")
        marker = "ViVeSecBox pairing e2e %s" % name
        status, raw = request(tls + "/api/v1/ui/save", "POST",
                              {"name": name, "text": "# %s\n" % marker, "format": "md"},
                              hdrs, ctx)
        reply = json.loads(raw.decode("utf-8") or "{}") if status == 200 else {}
        landed = os.path.join(wsfs_box.drive_folder(box.drive_root_vpath(drive)), name)
        ok = reply.get("transferred") is True and os.path.isfile(landed)
        if ok:
            with open(landed, "rb") as f:
                ok = marker.encode("utf-8") in f.read()
            os.remove(landed)
        check("save %s to the drive through ws-fs" % name, ok,
              reply.get("path") or reply.get("reason") or status)
    if sock is not None:
        try:
            sock.sendall(wsfs_box.wsfs.encode_frame(wsfs_box.wsfs.OP_CLOSE, b"", mask=True))
        except OSError:
            pass
        thread.join(10)  # the adapter answers the close; serve() then returns
        try:
            sock.close()
        except OSError:
            pass

    if args.matrix:
        matrix = args.matrix.rstrip("/") + "/api/v1/matrix/app/manifest"
        try:
            status, _ = request(matrix, context=ctx)
        except (ssl.SSLError, OSError, urllib.error.URLError) as e:
            status = e
        check("Matrix tunnel front accepts the box certificate", status == 200, status)
        ok, detail = _refused_without_certificate(matrix, args.pki, (400,))
        check("Matrix tunnel front refuses a client without it", ok, detail)

    print("%s: %d check(s) failed" % ("FAILED" if check.failed else "ALL PASSED",
                                       check.failed))
    return 1 if check.failed else 0


def main():
    ap = argparse.ArgumentParser(description="ViVeSecBox pairing simulator")
    ap.add_argument("command", choices=["pair", "e2e"])
    ap.add_argument("--aibox", default=box.DEFAULT_AIBOX,
                    help="plain (pairing) URL of the AIBox, e.g. http://HOST:8188")
    ap.add_argument("--tls", default=None,
                    help="mutual-TLS URL of the AIBox, e.g. https://HOST:8189")
    ap.add_argument("--matrix", default=None,
                    help="Matrix tunnel front, e.g. https://HOST:7476 (optional)")
    ap.add_argument("--pki", default=DEFAULT_PKI)
    ap.add_argument("--drive", default=None)
    ap.add_argument("--user", default=box.DEFAULT_USER)
    ap.add_argument("--drives-root", default=None,
                    help="folder whose sub-dirs are drives (default: sim/drives)")
    args = ap.parse_args()
    if args.drives_root:
        box.DRIVES_ROOT = wsfs_box.DRIVES_ROOT = os.path.abspath(args.drives_root)
    if args.command == "pair":
        try:
            print(pair(args.aibox, args.pki))
        except (PairingError, OSError, urllib.error.URLError) as e:
            print("pairing failed: %s" % e)
            return 1
        return 0
    if not args.tls:
        ap.error("e2e needs --tls")
    return e2e(args)


if __name__ == "__main__":
    sys.exit(main())
