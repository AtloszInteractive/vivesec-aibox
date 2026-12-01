"""The Matrix AI on the Office AI tile of the ViVeSecBox (P4 on the paired channel).

The frame of the Office AI tile relays only `/api/v1/ui/*` to this paired
adapter. So that the tile's app switcher can show the Matrix AI (the main app
of the box) without a sign-in, the adapter passes `/api/v1/ui/matrix/<path>`
on to the Matrix tunnel gateway as `/api/v1/matrix/<path>`, the way the tunnel
front does for the Matrix AI tile: the ViVeSecBox's `VVS-User`, `VVS-Session`
and `VVS-Permissions`, the relay key (a forward key of its own the gateway
accepts next to the front's) and the client certificate check marked passed.

That is true only here: service.py relays only on a paired adapter and only
over mutual TLS, where the TLS layer verified the ViVeSecBox client
certificate. The gateway then maps the ViVeSecBox user to its local account as
for the Matrix tile; the relay adds no identity and no rights of its own.

Settings: ADAPTER_MATRIX_RELAY_URL (the gateway, a loopback http:// URL) and
ADAPTER_MATRIX_RELAY_KEY_FILE (32 bytes or more). Unset, unreadable or not
loopback: no relay, the path answers 404. Stdlib only.
"""
import http.client
import os
import re
import sys
import urllib.parse

PREFIX = "/api/v1/ui/matrix/"
TARGET_PREFIX = "/api/v1/matrix/"
PATH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,255}$")
# What the gateway takes from the tunnel front: the UI's own headers and the
# ViVeSecBox identity. Everything else (VVS-Drive among them) stays here.
REQUEST_HEADERS = ("content-type", "accept", "accept-language", "x-store-path",
                   "x-store-overwrite", "x-template-name", "x-demo-drive")
IDENTITY_HEADERS = ("VVS-User", "VVS-Session", "VVS-Permissions")
FORWARD_KEY_HEADER = "X-Matrix-Forward-Key"
CLIENT_VERIFY_HEADER = "X-Matrix-Client-Verify"
PEER_HEADER = "X-Matrix-Peer"
HOP_BY_HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te",
              "trailer", "trailers", "transfer-encoding", "upgrade"}
TIMEOUT_SECONDS = 330
# As much as the tunnel front takes (client_max_body_size 64m).
MAX_BODY = 64 * 1024 * 1024
CHUNK = 64 * 1024


def _loopback(host):
    host = (host or "").strip().lower()
    return host in ("localhost", "::1") or host.startswith("127.")


def target(raw_path):
    """The gateway path of a relayed path, or None when it is not one."""
    path, sep, query = raw_path.partition("?")
    if not path.startswith(PREFIX):
        return None
    rest = path[len(PREFIX):].rstrip("/")
    if not PATH_RE.match(rest) or ".." in rest.split("/"):
        return None
    return TARGET_PREFIX + rest + (sep + query if query else "")


class Relay:
    def __init__(self, url="", key=b""):
        self.url = url
        self.key = key

    @property
    def enabled(self):
        return bool(self.url and self.key)

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        raw_url = (env.get("ADAPTER_MATRIX_RELAY_URL") or "").strip()
        key_file = (env.get("ADAPTER_MATRIX_RELAY_KEY_FILE") or "").strip()
        if not raw_url and not key_file:
            return cls()
        url = urllib.parse.urlsplit(raw_url)
        if url.scheme != "http" or not _loopback(url.hostname) or not url.port:
            sys.stderr.write("[adapter] ADAPTER_MATRIX_RELAY_URL=%r is not a loopback http:// URL "
                             "with a port: no Matrix relay\n" % raw_url)
            return cls()
        try:
            with open(key_file, "rb") as handle:
                key = handle.read().strip()
        except OSError as e:
            sys.stderr.write("[adapter] cannot read ADAPTER_MATRIX_RELAY_KEY_FILE %r (%s): no Matrix relay\n"
                             % (key_file, e.strerror))
            return cls()
        if len(key) < 32:
            sys.stderr.write("[adapter] ADAPTER_MATRIX_RELAY_KEY_FILE is shorter than 32 bytes: no Matrix relay\n")
            return cls()
        return cls(url, key)

    def forward(self, handler, body):
        """Relay the handler's request (its body already read) and stream the answer back."""
        path = target(handler.path)
        if path is None:
            handler._send(404, {"ok": False, "error": "not found"})
            return
        headers = {name: value for name, value in handler.headers.items() if name.lower() in REQUEST_HEADERS}
        for name in IDENTITY_HEADERS:
            value = handler.headers.get(name)
            if value is not None:
                headers[name] = value
        headers[FORWARD_KEY_HEADER] = self.key.decode("ascii", "replace")
        headers[CLIENT_VERIFY_HEADER] = "SUCCESS"
        headers[PEER_HEADER] = (handler.client_address or ("",))[0] or "relay"
        upstream = http.client.HTTPConnection(self.url.hostname, self.url.port, timeout=TIMEOUT_SECONDS)
        try:
            upstream.putrequest(handler.command, path, skip_accept_encoding=True)
            for name, value in headers.items():
                upstream.putheader(name, value)
            upstream.putheader("Content-Length", str(len(body)))
            upstream.endheaders(body or None)
            response = upstream.getresponse()
        except (OSError, http.client.HTTPException) as e:
            sys.stderr.write("[adapter] Matrix relay: gateway unreachable: %s\n" % e)
            upstream.close()
            handler._send(502, {"ok": False, "error": "service unavailable"})
            return
        try:
            handler.send_response(response.status)
            for name, value in response.getheaders():
                if name.lower() not in HOP_BY_HOP and name.lower() not in ("content-length", "server", "date"):
                    handler.send_header(name, value)
            declared = response.getheader("Content-Length")
            if declared is not None:
                handler.send_header("Content-Length", declared)
            handler.send_header("Connection", "close")
            handler.close_connection = True
            handler.end_headers()
            while True:
                chunk = response.read(CHUNK)
                if not chunk:
                    break
                handler.wfile.write(chunk)
        except OSError:
            pass
        finally:
            upstream.close()
