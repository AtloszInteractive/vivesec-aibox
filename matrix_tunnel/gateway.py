"""Matrix tunnel gateway: the ViVeSecBox proxy tunnel -> the standalone adapter.

On a shared DGX Spark the Matrix AI is not paired with the ViVeSecBox; the
ViVeSecBox only embeds its UI and relays the UI's API calls under
`/api/v1/matrix/` over its proxy tunnel. The path on the box:

    ViVeSecBox --mTLS--> tunnel front (nginx, client certificate checked against
    the ViVeSecBox CA) --loopback--> this gateway --VVS-Identity--> adapter

The gateway trusts the `VVS-User` header only on a request the front marked
with the shared forward key and a verified client certificate. It turns that
identity into the box's own identity token (auth_service `/auth/tunnel/token`:
only an administrator-mapped user gets one, or one the auth service creates)
and relays the call to the
adapter's `/api/v1/ui/` API with the headers the web login gate would send.
`VVS-Permissions` naming `owner` (the ViVeSecBox owner's requests) is passed on
as `owner`: the auth service may then make that user an administrator. The
header itself never reaches the adapter.
The adapter itself stays in standalone mode with ADAPTER_IDENTITY_MODE=require:
the tunnel adds no new trust to it.

  /api/v1/matrix/<path>  ->  adapter /api/v1/ui/<path>
  /api/v1/matrix/status  ->  adapter /api/v1/status
  /api/v1/matrix/init    ->  200 when the identity may use the box (also without a room:
                             the adapter gets the bare drive prefix), else 400
  /api/v1/matrix/end     ->  200: the ViVeSecBox closed the session (its token is dropped)
  /api/v1/matrix/auth/admin/<action>
                         ->  auth service /auth/admin/<action> (the admin page's users,
                             directory, clock and sign-in events), POST only. The
                             gateway sets `vvs_user` and `client`; the auth service
                             acts as the local user that identity is mapped to and
                             refuses it without the admin role.
  /api/v1/matrix/app/manifest, /api/v1/matrix/app/bundle/<sha256>
                         ->  the UI the Matrix bootloader loads (MATRIX_TUNNEL_APP_DIR:
                             manifest.json + bundle.json from scripts/matrix-bundle.mjs)

  /api/v1/matrix/apps    ->  answered here: the apps of this box the user may switch to
                             (the sign-in service's list of the user's apps, limited to
                             the routable ones), `current` the app of the path
  /api/v1/matrix/demo-config
                         ->  answered here: the user's rooms and the active one (below)
  /api/v1/matrix/apps/<id>/<path>
                         ->  the same routes for another app of this box (P4 app
                             switcher, MATRIX_TUNNEL_APPS), with that app's own token;
                             `apps/main/<path>` is `<path>`
  /api/v1/matrix/apps/viveflow/<call>
                         ->  ViveFlow, for a user whose account has its role (viveflow.py;
                             MATRIX_VIVEFLOW_URL)

The app files need the front's checks but no identity: they are the UI code,
the same for everybody, and the bootloader loads them before anything else.

The Office AI tile reaches the same routes through the paired Office AI adapter
(adapter/matrix_relay.py: its `/api/v1/ui/matrix/<path>` over mutual TLS). That
adapter marks its calls as the front does, with a forward key of its own
(MATRIX_TUNNEL_RELAY_KEY_FILE; unset or unreadable: no relay, the front still
works).

The Matrix tunnel belongs to the main app: a user who is not a member of main
gets no other app through it either (the tunnel refuses its main identity first).

The ViVeSecBox's `VVS-Drive` names one of its drives, not a room of this box,
so the main app ignores it. Another app (the paired Office AI, whose adapter
lists the ViVeSecBox user's drives among the rooms: AUTH_TUNNEL_PAIRED_BOX)
opens on the room that holds it when no room is named, else on its first room;
a drive the adapter does not list is never used. The rooms are the app adapter's room list (`/api/v1/ui/rooms`,
a paired app: its local rooms and the ViVeSecBox user's drives) or, where
the adapter has none, the token's rooms. Whether the ViVeSecBox passes the
user's room choice through the tunnel is an open question, so it is a setting,
MATRIX_TUNNEL_ROOM_CHOICE:
  off     the first room, no picker (default; also for an unknown value)
  header  the UI's `X-Demo-Drive` header names the room
  query   the `matrix_room` query parameter names it (for a tunnel that drops
          unknown headers); it is removed before the call is relayed
A named room is used only when it is one of the user's rooms; else the first.

Settings (environment): MATRIX_TUNNEL_HOST (loopback only, default 127.0.0.1),
MATRIX_TUNNEL_PORT (18476), MATRIX_TUNNEL_FORWARD_KEY_FILE (required),
MATRIX_TUNNEL_RELAY_KEY_FILE (empty: no Office AI tile relay),
MATRIX_ADAPTER_URL (http://127.0.0.1:8088), MATRIX_AUTH_URL
(http://127.0.0.1:8097), AUTH_SERVICE_KEY_FILE and AUTH_TUNNEL_KEY_FILE
(required), MATRIX_TUNNEL_TIMEOUT_SECONDS (330), MATRIX_TUNNEL_APP_DIR (empty:
no app files, 404), MATRIX_TUNNEL_APPS (`id=http://127.0.0.1:port,...`: the
adapters of the other apps; empty: main only; an invalid entry stops the
gateway), MATRIX_TUNNEL_ROOM_CHOICE (off), MATRIX_APP_LABELS (`id=name,...`: the
names of the apps in the UI's switcher; empty: the UI's own names),
MATRIX_VIVEFLOW_URL (ViveFlow on loopback; empty: none). Stdlib only.
"""
import base64
import hmac
import http.client
import json
import os
import re
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import viveflow  # noqa: E402

PREFIX = "/api/v1/matrix/"
ADAPTER_PREFIX = "/api/v1/ui/"
APP_PREFIX = PREFIX + "app/"
AUTH_ADMIN_PREFIX = PREFIX + "auth/admin/"
MAIN_APP = "main"
APP_ID_RE = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
ROOM_CHOICES = ("off", "header", "query")
ROOM_HEADER = "X-Demo-Drive"
ROOM_QUERY = "matrix_room"
ROOMS_CACHE_SECONDS = 30
DRIVE_ROOT = "/storage/drives"
# What the admin page may ask the authentication service (the same list as the
# web login gate, src/lib/auth/gate.server.ts ADMIN_ACTIONS).
AUTH_ADMIN_ACTIONS = frozenset(("users", "users/create", "users/update", "users/delete",
                                "users/reset-totp", "users/unlock", "users/reset-password",
                                "events", "system", "directory", "directory/map",
                                "directory/check"))
# Fields only the gateway may set on an administrative call.
AUTH_ADMIN_RESERVED = ("session", "vvs_user", "vvs_session", "client", "app")
MAX_ADMIN_BODY = 64 * 1024
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
FORWARD_KEY_HEADER = "X-Matrix-Forward-Key"
CLIENT_VERIFY_HEADER = "X-Matrix-Client-Verify"
PEER_HEADER = "X-Matrix-Peer"
PATH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,255}$")
# Request headers the UI may send through the tunnel; everything else is dropped.
REQUEST_HEADERS = ("content-type", "accept", "accept-language", "x-store-path",
                   "x-store-overwrite", "x-template-name")
# AL1: the ViVeSecBox frame socket rejects an HTTP error answer without its body, so
# the page lost why the box refused. A page that asks for it (this media type
# parameter in Accept, which the frame socket carries) gets a JSON error answer as a
# 200 with its status in STATUS_KEY; the page turns it back into the error it was.
ERRORS_IN_BODY = "vivesec-errors=body"
# The real frame socket does not pass that Accept parameter on: the page also puts
# this member first in a JSON body, taken off here before the body goes on.
ERRORS_FIELD = b'"vivesec_errors":"body"'
STATUS_KEY = "vivesec_http_status"
MAX_ERROR_BODY = 1024 * 1024
HOP_BY_HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te",
              "trailer", "trailers", "transfer-encoding", "upgrade"}
TOKEN_MARGIN_SECONDS = 30
REFUSAL_CACHE_SECONDS = 30
MAX_CACHE_ENTRIES = 5000
CHUNK = 64 * 1024


class ConfigError(Exception):
    pass


def is_loopback(host):
    host = (host or "").strip().lower()
    return host in ("localhost", "::1") or host.startswith("127.")


def read_key(path, what):
    try:
        with open(path, "rb") as handle:
            key = handle.read().strip()
    except OSError as e:
        raise ConfigError("cannot read the %s %s: %s" % (what, path, e.strerror))
    if len(key) < 32:
        raise ConfigError("the %s %s is shorter than 32 bytes" % (what, path))
    return key


class Settings:
    def __init__(self, env):
        def text(name, default=""):
            return (env.get(name) or "").strip() or default

        self.host = text("MATRIX_TUNNEL_HOST", "127.0.0.1")
        if not is_loopback(self.host):
            raise ConfigError("MATRIX_TUNNEL_HOST=%r is not a loopback address" % self.host)
        try:
            self.port = int(text("MATRIX_TUNNEL_PORT", "18476"))
            self.timeout = int(text("MATRIX_TUNNEL_TIMEOUT_SECONDS", "330"))
        except ValueError:
            raise ConfigError("MATRIX_TUNNEL_PORT and MATRIX_TUNNEL_TIMEOUT_SECONDS must be numbers")
        self.adapter = urllib.parse.urlsplit(text("MATRIX_ADAPTER_URL", "http://127.0.0.1:8088"))
        self.auth = urllib.parse.urlsplit(text("MATRIX_AUTH_URL", "http://127.0.0.1:8097"))
        for name, url in (("MATRIX_ADAPTER_URL", self.adapter), ("MATRIX_AUTH_URL", self.auth)):
            if url.scheme != "http" or not is_loopback(url.hostname):
                raise ConfigError("%s must be a loopback http:// URL" % name)
        files = {}
        for name in ("MATRIX_TUNNEL_FORWARD_KEY_FILE", "AUTH_SERVICE_KEY_FILE", "AUTH_TUNNEL_KEY_FILE"):
            files[name] = text(name)
            if not files[name]:
                raise ConfigError("%s is required" % name)
        self.forward_key = read_key(files["MATRIX_TUNNEL_FORWARD_KEY_FILE"], "forward key")
        # The Office AI adapter's relay (adapter/matrix_relay.py): a forward key of its own.
        # A broken one only turns that relay off; the tunnel front keeps working.
        self.relay_key = None
        relay_file = text("MATRIX_TUNNEL_RELAY_KEY_FILE")
        if relay_file:
            try:
                self.relay_key = read_key(relay_file, "relay key")
            except ConfigError as e:
                sys.stderr.write("[tunnel] %s: no relay from the Office AI tile\n" % e)
        self.service_key = read_key(files["AUTH_SERVICE_KEY_FILE"], "auth service key")
        self.tunnel_key = read_key(files["AUTH_TUNNEL_KEY_FILE"], "auth tunnel key")
        self.app_dir = text("MATRIX_TUNNEL_APP_DIR")
        self.adapters = {MAIN_APP: self.adapter}
        self.adapters.update(parse_apps(text("MATRIX_TUNNEL_APPS")))
        self.room_choice = text("MATRIX_TUNNEL_ROOM_CHOICE", "off").lower()
        if self.room_choice not in ROOM_CHOICES:
            sys.stderr.write("[tunnel] unknown MATRIX_TUNNEL_ROOM_CHOICE=%r: off\n" % self.room_choice)
            self.room_choice = "off"
        self.labels = parse_labels(text("MATRIX_APP_LABELS"))
        self.viveflow = None
        if text("MATRIX_VIVEFLOW_URL"):
            self.viveflow = urllib.parse.urlsplit(text("MATRIX_VIVEFLOW_URL"))
            if self.viveflow.scheme != "http" or not is_loopback(self.viveflow.hostname) or not self.viveflow.port:
                raise ConfigError("MATRIX_VIVEFLOW_URL must be a loopback http://host:port")
            if viveflow.APP in self.adapters:
                raise ConfigError("MATRIX_TUNNEL_APPS must not name viveflow")


def parse_labels(raw):
    """{app id: name} of MATRIX_APP_LABELS (`id=name,...`); a bad entry is left
    out (the UI then shows its own name for the app)."""
    labels = {}
    for entry in raw.split(","):
        app, sep, label = entry.partition("=")
        app, label = app.strip(), " ".join(label.split())
        if sep and APP_ID_RE.match(app) and 0 < len(label) <= 40 and label.isprintable():
            labels[app] = label
        elif entry.strip():
            sys.stderr.write("[tunnel] MATRIX_APP_LABELS entry ignored: %r\n" % entry.strip()[:64])
    return labels


def parse_apps(raw):
    """{app id: adapter URL} of MATRIX_TUNNEL_APPS (`id=http://127.0.0.1:port`,
    comma separated). Anything else is a ConfigError: the gateway does not
    start rather than route an app somewhere unexpected."""
    apps = {}
    for entry in raw.split(","):
        entry = entry.strip()
        if not entry:
            continue
        app, sep, url = entry.partition("=")
        app = app.strip()
        if not sep or not APP_ID_RE.match(app) or app == MAIN_APP or app in apps:
            raise ConfigError("MATRIX_TUNNEL_APPS: %r is not `id=URL` with a new app id" % entry)
        parsed = urllib.parse.urlsplit(url.strip())
        try:
            port = parsed.port
        except ValueError:
            port = None
        if parsed.scheme != "http" or not is_loopback(parsed.hostname) or not port or parsed.path not in ("", "/"):
            raise ConfigError("MATRIX_TUNNEL_APPS: the URL of %s must be a loopback http://host:port" % app)
        apps[app] = parsed
    return apps


def encode_drive(path):
    """`VVS-Drive` as the adapter reads it: urlsafe base64 of the UTF-8 path."""
    return base64.urlsafe_b64encode(path.encode("utf-8")).decode("ascii")


def is_owner(permissions):
    """The ViVeSecBox sends `VVS-Permissions: write,owner` on the requests of
    the user who owns it; that user may administer the box (auth service
    AUTH_TUNNEL_OWNER_ADMIN)."""
    return "owner" in {part.strip().lower() for part in (permissions or "").split(",")}


def route(raw_path):
    """(app, rest, query) of a tunnel path, or None. `rest` is the path below
    the app's prefix without a trailing slash; `query` has `matrix_room`
    removed, the rest of it byte for byte."""
    path, _, query = raw_path.partition("?")
    if not path.startswith(PREFIX):
        return None
    rest = path[len(PREFIX):].rstrip("/")
    if not PATH_RE.match(rest) or any(part in ("", ".", "..") for part in rest.split("/")):
        return None
    app = MAIN_APP
    if rest.startswith("apps/"):
        parts = rest.split("/", 2)
        if len(parts) < 3 or not APP_ID_RE.match(parts[1]):
            return None
        app, rest = parts[1], parts[2]
    query = "&".join(part for part in query.split("&")
                     if part and not part.startswith(ROOM_QUERY + "="))
    return app, rest, query


def room_hint(raw_path):
    """The room the `matrix_room` query parameter names, or None."""
    values = urllib.parse.parse_qs(raw_path.partition("?")[2]).get(ROOM_QUERY)
    return values[0] if values else None


def adapter_path(rest, query):
    """The adapter path of a tunnel route."""
    if rest == "status":
        return "/api/v1/status"
    return ADAPTER_PREFIX + rest + ("?" + query if query else "")


def _norm_room(path):
    return path.strip().rstrip("/")


def named_room(rooms, hint):
    """The room `hint` names when the user has it, else None."""
    if hint:
        wanted = _norm_room(hint)
        for room in rooms:
            if _norm_room(room) == wanted:
                return room
    return None


def active_room(rooms, hint):
    """The named room when the user has it, else the first room, else None."""
    return named_room(rooms, hint) or (rooms[0] if rooms else None)


def box_room(rooms, header):
    """The room of the user's rooms that holds the drive the ViVeSecBox's own
    `VVS-Drive` names (urlsafe base64), or None: a ViVeSecBox drive the app
    adapter does not list stays out."""
    raw = (header or "").strip()
    if not raw:
        return None
    try:
        path = base64.urlsafe_b64decode((raw + "=" * (-len(raw) % 4)).encode("ascii")).decode("utf-8")
    except (ValueError, UnicodeError):
        return None
    wanted = _norm_room(path) + "/"
    for room in rooms:
        if wanted.startswith(_norm_room(room) + "/") and _norm_room(room):
            return room
    return None


def with_slash(path):
    return _norm_room(path) + "/"


def app_file(app_dir, path):
    """(status, body, content type, cache control) of an app path. The bundle is
    only served under the digest the current manifest names."""
    if not app_dir:
        return 404, None, None, None
    rest = path.split("?", 1)[0][len(APP_PREFIX):].rstrip("/")
    try:
        with open(os.path.join(app_dir, "manifest.json"), "rb") as handle:
            manifest_bytes = handle.read()
        manifest = json.loads(manifest_bytes)
    except (OSError, ValueError):
        return 503, None, None, None
    if rest == "manifest":
        return 200, manifest_bytes, "application/json; charset=utf-8", "no-store"
    digest = rest[len("bundle/"):] if rest.startswith("bundle/") else ""
    expected = (manifest.get("bundle") or {}).get("sha256")
    if not SHA256_RE.match(digest) or digest != expected:
        return 404, None, None, None
    try:
        with open(os.path.join(app_dir, "bundle.json"), "rb") as handle:
            body = handle.read()
    except OSError:
        return 503, None, None, None
    return 200, body, "application/json; charset=utf-8", "public, max-age=31536000, immutable"


def auth_post(settings, path, body):
    """(status, answer) of a call to the auth service with both keys."""
    data = json.dumps(body).encode("utf-8")
    connection = http.client.HTTPConnection(settings.auth.hostname, settings.auth.port or 80, timeout=10)
    try:
        connection.request("POST", path, data, {
            "Content-Type": "application/json",
            "X-Auth-Service-Key": settings.service_key.decode("ascii"),
            "X-Auth-Tunnel-Key": settings.tunnel_key.decode("ascii")})
        response = connection.getresponse()
        answer = json.loads(response.read() or b"{}")
        return response.status, answer if isinstance(answer, dict) else {}
    finally:
        connection.close()


class Identities:
    """Identity tokens from the auth service, cached per ViVeSecBox session and
    app until shortly before they expire. A refusal is remembered briefly, so
    an unmapped user cannot turn every request into an auth service call."""

    def __init__(self, settings, clock=time.time):
        self.settings = settings
        self.clock = clock
        self._lock = threading.Lock()
        self._cache = {}

    def _ask(self, vvs_user, vvs_session, owner, app):
        body = {"vvs_user": vvs_user, "vvs_session": vvs_session, "owner": owner}
        if app != MAIN_APP:
            body["app"] = app
        return auth_post(self.settings, "/auth/tunnel/token", body)

    def get(self, vvs_user, vvs_session, owner=False, app=MAIN_APP):
        """(status, identity) -- identity is {token, username, drives, apps} on 200."""
        key = (vvs_user, vvs_session, owner, app)
        now = self.clock()
        with self._lock:
            cached = self._cache.get(key)
            if cached and cached[0] > now:
                return cached[1], cached[2]
        try:
            status, answer = self._ask(vvs_user, vvs_session, owner, app)
        except (OSError, ValueError, http.client.HTTPException) as e:
            sys.stderr.write("[tunnel] auth service unreachable: %s\n" % e)
            return 503, None
        if status == 200 and answer.get("token"):
            user = answer.get("user") or {}
            apps = answer.get("apps")
            identity = {"token": answer["token"], "username": user.get("username") or "",
                        "drives": [d for d in user.get("drives") or [] if isinstance(d, str)],
                        "apps": [a for a in apps if isinstance(a, str)] if isinstance(apps, list) else [app],
                        "rooms": None}
            until = min(float(answer.get("expires_at") or 0) - TOKEN_MARGIN_SECONDS, now + 3600)
            entry = (until, 200, identity)
        elif status in (400, 403):
            # The administrator maps this id with `manage.py tunnel-map set`; the
            # refusal cache keeps this to one line per user and session in 30 s.
            sys.stderr.write("[tunnel] identity not accepted: VVS-User=%s app=%s\n" % (vvs_user[:128], app))
            entry = (now + REFUSAL_CACHE_SECONDS, 403, None)
        else:
            sys.stderr.write("[tunnel] auth service answered %d: %s\n" % (status, answer.get("error")))
            return 503, None
        with self._lock:
            if len(self._cache) >= MAX_CACHE_ENTRIES:
                self._cache = {k: v for k, v in self._cache.items() if v[0] > now}
                if len(self._cache) >= MAX_CACHE_ENTRIES:
                    self._cache.clear()
            self._cache[key] = entry
        return entry[1], entry[2]

    def rooms(self, app, identity):
        """The rooms of an identity in an app: the adapter's room list (a paired
        app: local rooms and the linked ViVeSecBox user's drives), the token's
        rooms where the adapter has no list (404), none on any other failure.
        Kept with the token for ROOMS_CACHE_SECONDS."""
        now = self.clock()
        held = identity.get("rooms")
        if held and now - held[0] < ROOMS_CACHE_SECONDS:
            return held[1]
        url = self.settings.adapters[app]
        connection = http.client.HTTPConnection(url.hostname, url.port or 80, timeout=10)
        try:
            connection.request("GET", ADAPTER_PREFIX + "rooms",
                               headers={"VVS-Identity": identity["token"], "VVS-User": identity["username"]})
            response = connection.getresponse()
            data = response.read()
            status = response.status
        except (OSError, http.client.HTTPException) as e:
            sys.stderr.write("[tunnel] the %s adapter did not list the rooms: %s\n" % (app, e))
            return []
        finally:
            connection.close()
        if status == 404:
            rooms = list(identity["drives"])
        elif status == 200:
            try:
                answer = json.loads(data or b"{}")
            except ValueError:
                answer = {}
            drives = answer.get("drives") if isinstance(answer, dict) else None
            rooms = [d for d in drives if isinstance(d, str) and d.startswith("/")] if isinstance(drives, list) else []
        else:
            sys.stderr.write("[tunnel] the %s adapter did not list the rooms: HTTP %d\n" % (app, status))
            return []
        identity["rooms"] = (now, rooms)
        return rooms

    def forget(self, vvs_user, vvs_session):
        with self._lock:
            for key in [k for k in self._cache if k[0] == vvs_user and k[1] == vvs_session]:
                del self._cache[key]

    def clear(self):
        """After an administrator changed users: every token is asked for again,
        so new roles and rooms apply at once."""
        with self._lock:
            self._cache.clear()


class Handler(BaseHTTPRequestHandler):
    server_version = "matrix-tunnel"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        if "/apps/viveflow/ws/" not in getattr(self, "path", ""):  # an open page asks all the time
            sys.stderr.write("[tunnel] %s\n" % (fmt % args))

    def _errors_in_body(self):
        return getattr(self, "_errors_asked", False) or \
            ERRORS_IN_BODY in (self.headers.get("Accept") or "").replace(" ", "").lower()

    def _take_errors_field(self):
        """Read the head of a POST body: when it starts with ERRORS_FIELD (the page
        asks for its errors in the body there too, the frame socket drops the
        Accept parameter), take that off; the rest of the body stays unread."""
        self._errors_asked, self._head = False, b""
        if self.command != "POST" or self.headers.get("Transfer-Encoding"):
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return
        size = len(ERRORS_FIELD) + 2
        if length < size:
            return
        head = self.rfile.read(size)
        self._head = head
        if head[:1] == b"{" and head[1:-1] == ERRORS_FIELD and head[-1:] in (b",", b"}"):
            self._errors_asked = True
            self._head = b"{" if head[-1:] == b"," else b"{}"

    def _body_length(self):
        """The length of the body as the page meant it, or None when it is no number."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None
        return length - self._taken()

    def _taken(self):
        return len(ERRORS_FIELD) + 2 - len(self._head) if self._errors_asked else 0

    def _json(self, status, payload):
        if status >= 400 and isinstance(payload, dict) and self._errors_in_body():
            payload, status = dict(payload, **{STATUS_KEY: status}), 200
        data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.close_connection = True
        self.end_headers()
        self.wfile.write(data)

    def _from_front(self):
        presented = (self.headers.get(FORWARD_KEY_HEADER) or "").strip().encode("utf-8")
        settings = self.server.settings
        known = hmac.compare_digest(presented, settings.forward_key)
        if settings.relay_key is not None:
            known = hmac.compare_digest(presented, settings.relay_key) or known
        return bool(presented) and known and self.headers.get(CLIENT_VERIFY_HEADER) == "SUCCESS"

    def _handle(self):
        if not self._from_front():
            # Only the tunnel front may call: a request that did not pass the
            # ViVeSecBox client certificate check must never carry an identity.
            self._json(403, {"ok": False, "error": "forbidden"})
            return
        self._take_errors_field()
        routed = route(self.path)
        settings = self.server.settings
        relay = self.server.viveflow
        if routed is None or (routed[0] not in settings.adapters and not (relay and routed[0] == viveflow.APP)):
            self._json(404, {"ok": False, "error": "not found"})
            return
        app, rest, query = routed
        if app == viveflow.APP and rest in ("status", "end", "init", "apps"):
            self._json(404, {"ok": False, "error": "not found"})
            return
        if app == MAIN_APP and self.path.startswith(APP_PREFIX):
            self._app()
            return
        if rest == "status":
            # The ViVeSecBox polls it without a user (presence, licence), and the
            # adapter answers it to anybody: no identity is needed or passed on.
            self._relay(app, adapter_path(rest, query), None, None, None)
            return
        if rest == "end":
            # The ViVeSecBox closes a frame socket session: drop its cached tokens.
            self.server.identities.forget((self.headers.get("VVS-User") or "").strip(),
                                          (self.headers.get("VVS-Session") or "").strip()[:256])
            self._json(200, {"ok": True})
            return
        init = rest == "init"
        vvs_user = (self.headers.get("VVS-User") or "").strip()
        vvs_session = (self.headers.get("VVS-Session") or "").strip()[:256]
        if not vvs_user:
            self._json(400 if init else 401, {"ok": False, "accepted": False, "error": "no identity"})
            return
        owner = is_owner(self.headers.get("VVS-Permissions"))
        # The tunnel is the main app's: its identity comes first, for every app.
        status, identity = self.server.identities.get(vvs_user, vvs_session, owner)
        main_identity = identity
        if identity is not None and app != MAIN_APP:
            if app not in identity["apps"]:
                identity, status = None, 403
            elif app != viveflow.APP:
                status, identity = self.server.identities.get(vvs_user, vvs_session, owner, app)
        if identity is None:
            if init:
                self._json(400, {"ok": False, "accepted": False, "error": "identity not accepted"})
            elif status == 503:
                self._json(503, {"ok": False, "error": "sign-in unavailable"})
            else:
                self._json(403, {"ok": False, "error": "identity not accepted"})
            return
        if app == viveflow.APP:
            self._viveflow(rest, vvs_user)
            return
        if rest == "apps":
            # Main first (the tunnel needs it), then the user's other apps this gateway routes.
            others = [a for a in main_identity["apps"] if a != MAIN_APP
                      and (a in settings.adapters or (relay and a == viveflow.APP))]
            apps = [MAIN_APP] + sorted(set(others), key=others.index)
            self._json(200, {"ok": True, "current": app, "apps": apps,
                             "labels": {a: settings.labels[a] for a in apps if a in settings.labels}})
            return
        if rest.startswith("auth/admin/"):
            self._auth_admin(rest[len("auth/admin/"):], vvs_user, app)
            return
        rooms = self.server.identities.rooms(app, identity)
        if settings.room_choice == "header":
            hint = self.headers.get(ROOM_HEADER)
        elif settings.room_choice == "query":
            hint = room_hint(self.path)
        else:
            hint = None
        room = named_room(rooms, hint)
        if room is None and app != MAIN_APP:
            # Another app (the paired Office AI) opens on the ViVeSecBox drive the
            # user is on, when its adapter lists it among the user's rooms (Y2).
            room = box_room(rooms, self.headers.get("VVS-Drive"))
        if room is None:
            room = active_room(rooms, None)
        if rest == "demo-config":
            # The room picker of the embedded UI: the rooms come from the token or
            # the adapter, never from the drive listing of the box.
            choice = settings.room_choice != "off"
            self._json(200, {"drive": with_slash(room) if room else "", "driveRoot": DRIVE_ROOT,
                             "picker": choice and len(rooms) > 1,
                             "drives": [with_slash(r) for r in rooms] if choice else
                             ([with_slash(room)] if room else []),
                             "room_via": settings.room_choice})
            return
        if room is None and init:
            # A user without a room may still use the box: the handshake names the
            # bare prefix, so the app loads and says no room is assigned (adapter
            # init, need_drive=False). Every other call goes without a drive.
            room = with_slash(DRIVE_ROOT)
        self._relay(app, adapter_path(rest, query), identity, vvs_user, vvs_session, room)

    def _viveflow(self, rest, vvs_user):
        length = self._body_length()
        if self.command != "POST" or length is None or length < 0 or self.headers.get("Transfer-Encoding"):
            self._json(405 if self.command != "POST" else 400, {"ok": False, "error": "bad_request"})
            return
        if length > viveflow.MAX_REQUEST:
            self._json(413, {"ok": False, "error": "too_large"})
            return
        raw = self._head + self.rfile.read(length - len(self._head))
        self.server.viveflow.handle(self, rest, vvs_user, (self.headers.get(PEER_HEADER) or "tunnel").strip()[:64], raw)

    def _auth_admin(self, action, vvs_user, app):
        if action not in AUTH_ADMIN_ACTIONS:
            self._json(404, {"ok": False, "error": "not_found"})
            return
        if self.command != "POST":
            self._json(405, {"ok": False, "error": "method_not_allowed"})
            return
        length = self._body_length()
        if length is None:
            length = -1
        if length < 0 or length > MAX_ADMIN_BODY or self.headers.get("Transfer-Encoding"):
            self._json(413 if length > MAX_ADMIN_BODY else 400, {"ok": False, "error": "bad_request"})
            return
        try:
            raw = self._head + self.rfile.read(length - len(self._head))
            body = json.loads(raw.decode("utf-8")) if length else {}
        except (ValueError, UnicodeDecodeError):
            body = None
        if not isinstance(body, dict):
            self._json(400, {"ok": False, "error": "bad_request"})
            return
        for name in AUTH_ADMIN_RESERVED:
            body.pop(name, None)
        body["vvs_user"] = vvs_user
        body["client"] = (self.headers.get(PEER_HEADER) or "tunnel").strip()[:64]
        if app != MAIN_APP:
            body["app"] = app
        try:
            status, answer = auth_post(self.server.settings, "/auth/admin/" + action, body)
        except (OSError, ValueError, http.client.HTTPException) as e:
            sys.stderr.write("[tunnel] auth service unreachable: %s\n" % e)
            self._json(503, {"ok": False, "error": "auth_unavailable"})
            return
        if status == 200 and (action.startswith("users/") or action == "directory/map"):
            self.server.identities.clear()
        self._json(status, answer)

    def _app(self):
        if self.command != "GET":
            self._json(405, {"ok": False, "error": "method not allowed"})
            return
        status, body, content_type, cache = app_file(self.server.settings.app_dir, self.path)
        if body is None:
            self._json(status, {"ok": False, "error": "not found" if status == 404 else "app unavailable"})
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("Connection", "close")
        self.close_connection = True
        self.end_headers()
        self.wfile.write(body)

    def _relay(self, app, target, identity, vvs_user, vvs_session, room=None):
        headers = {name: value for name, value in self.headers.items() if name.lower() in REQUEST_HEADERS}
        for name in [n for n in headers if n.lower() == "accept"]:
            # The adapter answers with its real status (a 401 makes the token go, below);
            # the error goes into the body here.
            kept = [part for part in headers[name].split(",")
                    if ERRORS_IN_BODY not in part.replace(" ", "").lower()]
            if kept:
                headers[name] = ",".join(kept)
            else:
                del headers[name]
        headers["X-Forwarded-For"] = (self.headers.get(PEER_HEADER) or "tunnel").strip()[:64]
        if identity is not None:
            headers.update({"VVS-Identity": identity["token"], "VVS-User": identity["username"]})
            if room:
                headers["VVS-Drive"] = encode_drive(room)
        length = self._body_length()
        if length is None:
            self._json(400, {"ok": False, "error": "bad length"})
            return
        if self.headers.get("Transfer-Encoding"):
            self._json(411, {"ok": False, "error": "length required"})
            return
        settings = self.server.settings
        adapter = settings.adapters[app]
        upstream = http.client.HTTPConnection(adapter.hostname, adapter.port or 80, timeout=settings.timeout)
        try:
            upstream.putrequest(self.command, target, skip_accept_encoding=True)
            for name, value in headers.items():
                upstream.putheader(name, value)
            upstream.putheader("Content-Length", str(length))
            upstream.endheaders()
            if self._head:
                upstream.send(self._head)
            remaining = length - len(self._head)
            while remaining > 0:
                chunk = self.rfile.read(min(CHUNK, remaining))
                if not chunk:
                    raise ConnectionError("the request body ended early")
                upstream.send(chunk)
                remaining -= len(chunk)
            response = upstream.getresponse()
        except (OSError, http.client.HTTPException) as e:
            sys.stderr.write("[tunnel] adapter unreachable: %s\n" % e)
            self._json(502, {"ok": False, "error": "service unavailable"})
            upstream.close()
            return
        try:
            if response.status == 401 and identity is not None:
                # The adapter refused the token (rotated key, clock): ask again next time.
                self.server.identities.forget(vvs_user, vvs_session)
            if response.status >= 400 and self._errors_in_body() and \
                    "json" in (response.getheader("Content-Type") or "").lower():
                data = response.read(MAX_ERROR_BODY + 1)
                try:
                    answer = json.loads(data.decode("utf-8")) if len(data) <= MAX_ERROR_BODY else None
                except (ValueError, UnicodeDecodeError):
                    answer = None
                if not isinstance(answer, dict):
                    answer = {"ok": False, "error": "HTTP %d" % response.status}
                self._json(response.status, answer)
                return
            self.send_response(response.status)
            for name, value in response.getheaders():
                if name.lower() not in HOP_BY_HOP and name.lower() not in ("content-length", "server", "date"):
                    self.send_header(name, value)
            declared = response.getheader("Content-Length")
            if declared is not None:
                self.send_header("Content-Length", declared)
            self.send_header("Connection", "close")
            self.close_connection = True
            self.end_headers()
            while True:
                chunk = response.read(CHUNK)
                if not chunk:
                    break
                self.wfile.write(chunk)
        except OSError:
            pass
        finally:
            upstream.close()

    do_GET = do_POST = _handle

    def _not_allowed(self):
        self._json(405, {"ok": False, "error": "method not allowed"})

    do_PUT = do_DELETE = do_PATCH = do_HEAD = _not_allowed


class Gateway(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, settings, identities=None):
        self.settings = settings
        self.identities = identities or Identities(settings)
        self.viveflow = viveflow.Relay(settings.viveflow, lambda vvs_user, peer: auth_post(
            settings, "/auth/viveflow/launch", {"vvs_user": vvs_user, "client": peer})) if settings.viveflow else None
        super().__init__((settings.host, settings.port), Handler)


def main():
    try:
        settings = Settings(os.environ)
        server = Gateway(settings)
    except (ConfigError, OSError) as e:
        sys.stderr.write("[tunnel] not starting: %s\n" % e)
        return 2
    sys.stderr.write("[tunnel] listening on %s:%d -> %s (rooms: %s)\n"
                     % (settings.host, settings.port,
                        ", ".join("%s %s" % (app, url.geturl()) for app, url in settings.adapters.items()),
                        settings.room_choice))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
