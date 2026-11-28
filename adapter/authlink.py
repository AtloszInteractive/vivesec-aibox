"""The link between a ViVeSecBox user and a local account (P3).

On a paired box the auth service keeps the links; the adapter only relays the
ViVeSecBox user's half of the short-code flow (preview, confirm) and asks for
the local rooms a linked ViVeSecBox user may read. The calls go to the auth
service on loopback, authenticated with the link key (a file shared with the
auth service only); the ViVeSecBox user is always the one the mutual-TLS
channel asserted, never one from the request body.

Stdlib only. A missing or invalid configuration disables the feature: the link
endpoints answer 404 and no ViVeSecBox user gets local rooms.
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

LINK_KEY_HEADER = "X-Auth-Link-Key"
LOOPBACK_HOSTS = ("127.0.0.1", "::1", "localhost")
MAX_RESPONSE_BYTES = 65536


class LinkError(Exception):
    """The auth service refused a link call; `code` is its error code."""

    def __init__(self, status, code):
        super().__init__(code)
        self.status = status
        self.code = code


def _warn(message):
    sys.stderr.write("[adapter] link: %s\n" % message)


def parse_url(raw, warn=_warn):
    """The auth service base URL, or None. Only plain HTTP on loopback: the
    link key must never leave the box."""
    value = (raw or "").strip().rstrip("/")
    if not value:
        return None
    try:
        parsed = urllib.parse.urlsplit(value)
        parsed.port  # noqa: B018 - raises on an invalid port
    except ValueError:
        parsed = None
    if parsed is None or parsed.scheme != "http" or parsed.hostname not in LOOPBACK_HOSTS \
            or parsed.path or parsed.query or parsed.fragment or parsed.username or parsed.password:
        warn("ADAPTER_AUTH_URL=%r is not a loopback http://host:port URL: links off" % raw)
        return None
    return value


class AuthLink:
    def __init__(self, url, key_file, app, timeout=5):
        self.url = url or None
        self.key_file = key_file or None
        self.app = app or None
        self.timeout = timeout
        # No proxy: the auth service is on loopback.
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    @classmethod
    def from_env(cls, env=None, warn=_warn):
        env = env if env is not None else os.environ
        url = parse_url(env.get("ADAPTER_AUTH_URL"), warn)
        key_file = (env.get("ADAPTER_LINK_KEY_FILE") or "").strip() or None
        app = (env.get("ADAPTER_IDENTITY_APP") or "").strip() or None
        if url and not (key_file and app):
            warn("ADAPTER_AUTH_URL is set without ADAPTER_LINK_KEY_FILE and ADAPTER_IDENTITY_APP: links off")
            url = None
        return cls(url, key_file, app)

    @property
    def enabled(self):
        return bool(self.url and self.key_file and self.app)

    def _key(self):
        try:
            with open(self.key_file, "rb") as f:
                key = f.read(4096).strip()
        except OSError:
            key = b""
        if not key:
            raise LinkError(503, "link_unavailable")
        return key.decode("ascii", "replace")

    def _call(self, path, vvs_user, **fields):
        if not self.enabled:
            raise LinkError(404, "not_found")
        body = dict(fields, vvs_user=vvs_user, app=self.app, client="adapter")
        request = urllib.request.Request(
            self.url + path, data=json.dumps(body).encode("utf-8"), method="POST",
            headers={"Content-Type": "application/json", LINK_KEY_HEADER: self._key()})
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                payload = json.loads(response.read(MAX_RESPONSE_BYTES).decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                code = json.loads(e.read(MAX_RESPONSE_BYTES).decode("utf-8")).get("error")
            except (ValueError, UnicodeDecodeError, AttributeError, OSError):
                code = None
            # The link key and the route are ours: their failures are the box's.
            if e.code in (401, 404) or not isinstance(code, str):
                raise LinkError(503, "link_unavailable")
            raise LinkError(e.code, code)
        except (OSError, ValueError, UnicodeDecodeError):
            raise LinkError(503, "link_unavailable")
        if not isinstance(payload, dict) or not payload.get("ok"):
            raise LinkError(503, "link_unavailable")
        return payload

    @staticmethod
    def _account(payload):
        return {"username": payload.get("username"), "display_name": payload.get("display_name") or ""}

    def preview(self, vvs_user, code):
        return self._account(self._call("/auth/link/preview", vvs_user, code=code))

    def confirm(self, vvs_user, code):
        return self._account(self._call("/auth/link/confirm", vvs_user, code=code))

    def status(self, vvs_user):
        """The local account `vvs_user` is linked to: username None when none."""
        payload = self._call("/auth/link/rooms", vvs_user)
        if not payload.get("username"):
            return {"username": None, "display_name": ""}
        return self._account(payload)

    def rooms(self, vvs_user):
        """The local rooms of the account linked to `vvs_user`; [] when there is
        no link or the auth service cannot be asked (fail closed)."""
        try:
            payload = self._call("/auth/link/rooms", vvs_user)
        except LinkError as e:
            if e.status != 404:
                _warn("local rooms of %r unavailable: %s" % (vvs_user, e.code))
            return []
        drives = payload.get("drives")
        if not payload.get("username") or not isinstance(drives, list):
            return []
        return [d for d in drives if isinstance(d, str)]
