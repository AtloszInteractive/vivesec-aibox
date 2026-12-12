"""The link between a ViVeSecBox user and a local account (P3).

On a paired box the auth service keeps the links; the adapter asks for the
local account of the ViVeSecBox user of its mTLS channel (the one the tunnel
signs it in as, created when it has none: its roles, groups and rooms here),
relays that user's administration calls when the account is an administrator,
and, with the link codes on, the ViVeSecBox user's half of the short-code flow
(preview, confirm). The calls go to the auth
service on loopback, authenticated with the link key (a file shared with the
auth service only); the ViVeSecBox user is always the one the mutual-TLS
channel asserted, never one from the request body.

Stdlib only. A missing or invalid configuration disables the feature: the link
endpoints answer 404 and no ViVeSecBox user gets a local account.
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
# An administrative answer lists every member of the app.
MAX_ADMIN_RESPONSE_BYTES = 8 * 1024 * 1024
NO_ACCOUNT = {"username": None, "display_name": "", "roles": [], "groups": [], "drives": []}
PRINCIPAL_STATES = ("active", "suspended", "revoked")
DELETED_PRINCIPAL = {"state": "deleted", "username": None, "roles": [], "groups": [], "drives": [],
                     "vvs_user": None}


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
        # The app the calls are about: the instance's own app, main (the Matrix) by default.
        app = (env.get("ADAPTER_IDENTITY_APP") or "").strip() or "main"
        if url and not key_file:
            warn("ADAPTER_AUTH_URL is set without ADAPTER_LINK_KEY_FILE: links off")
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

    def _post(self, path, body, limit=MAX_RESPONSE_BYTES):
        """(HTTP status, JSON object or None) of one call; OSError and the like
        when the auth service cannot be reached."""
        request = urllib.request.Request(
            self.url + path, data=json.dumps(body).encode("utf-8"), method="POST",
            headers={"Content-Type": "application/json", LINK_KEY_HEADER: self._key()})
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                status, raw = response.status, response.read(limit)
        except urllib.error.HTTPError as e:
            try:
                status, raw = e.code, e.read(limit)
            except OSError:
                status, raw = e.code, b""
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            payload = None
        return status, payload if isinstance(payload, dict) else None

    def _call(self, path, vvs_user, **fields):
        if not self.enabled:
            raise LinkError(404, "not_found")
        body = dict(fields, vvs_user=vvs_user, app=self.app, client="adapter")
        try:
            status, payload = self._post(path, body)
        except (OSError, ValueError):
            raise LinkError(503, "link_unavailable")
        if status != 200:
            code = payload.get("error") if payload else None
            # The link key and the route are ours: their failures are the box's.
            if status in (401, 404) or not isinstance(code, str):
                raise LinkError(503, "link_unavailable")
            raise LinkError(status, code)
        if not payload or not payload.get("ok"):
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

    def account(self, vvs_user, owner=False):
        """The local account of `vvs_user` (the one the tunnel signs it in as,
        created when it has none), with its roles, groups and rooms in this
        app; NO_ACCOUNT when it has none or the auth service cannot be asked
        (fail closed). `owner`: the ViVeSecBox marked the request as its
        owner's."""
        try:
            payload = self._call("/auth/link/account", vvs_user, owner=bool(owner))
        except LinkError as e:
            if e.status != 404:
                _warn("account of %r unavailable: %s" % (vvs_user, e.code))
            return dict(NO_ACCOUNT)
        name = payload.get("username")
        if not isinstance(name, str) or not name:
            return dict(NO_ACCOUNT)

        def strings(field):
            value = payload.get(field)
            return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []

        display = payload.get("display_name")
        return {"username": name, "display_name": display if isinstance(display, str) else "",
                "roles": strings("roles"), "groups": strings("groups"), "drives": strings("drives")}

    def principal(self, username):
        """A local account of this app as a scheduled run needs it, without a session
        (/auth/link/principal): {"state", "username", "roles", "groups", "drives",
        "vvs_user"}. `state` is `active`, `suspended`, `revoked` or `deleted` (the
        auth service does not know the name); only an active account carries rights.
        LinkError(503) when the auth service cannot answer: never a grant."""
        if not self.enabled:
            raise LinkError(404, "not_found")
        try:
            status, payload = self._post("/auth/link/principal",
                                         {"username": username, "app": self.app,
                                          "client": "adapter"})
        except (OSError, ValueError):
            raise LinkError(503, "link_unavailable")
        if status == 404 and payload is not None and payload.get("error") == "user_not_found":
            return dict(DELETED_PRINCIPAL, username=username)
        if status != 200 or not payload or not payload.get("ok"):
            raise LinkError(503, "link_unavailable")
        state = payload.get("state")
        if state not in PRINCIPAL_STATES:
            raise LinkError(503, "link_unavailable")
        if state != "active":
            return dict(DELETED_PRINCIPAL, username=username, state=state)

        def strings(field):
            value = payload.get(field)
            return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []

        linked = payload.get("vvs_user")
        return {"state": state, "username": username, "roles": strings("roles"),
                "groups": strings("groups"), "drives": strings("drives"),
                "vvs_user": linked if isinstance(linked, str) and linked else None}

    def admin(self, action, vvs_user, body, client=""):
        """Relay one `/auth/admin/<action>` call of the app's administration
        page for `vvs_user` (the auth service checks that its account holds
        the admin role): (HTTP status, JSON answer)."""
        if not self.enabled:
            return 404, {"ok": False, "error": "not_found"}
        body = dict(body, vvs_user=vvs_user, app=self.app, client=client or "adapter")
        try:
            status, payload = self._post("/auth/admin/" + action, body, MAX_ADMIN_RESPONSE_BYTES)
        except LinkError as e:
            return e.status, {"ok": False, "error": e.code}
        except (OSError, ValueError):
            return 503, {"ok": False, "error": "link_unavailable"}
        if payload is None or (status in (401, 404) and payload.get("error") in ("link_key", "not_found")):
            # The key and the route are ours: their failures are the box's.
            return 503, {"ok": False, "error": "link_unavailable"}
        return status, payload
