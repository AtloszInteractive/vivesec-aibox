"""ViVeSec AI Box authentication service (E27 S3): the HTTP front.

Internal only: it listens on loopback and answers only callers that present
the service key (`X-Auth-Service-Key`, the content of AUTH_SERVICE_KEY_FILE).
Its one caller is the web UI server, which turns the answers into the browser
session cookie and hands the identity tokens to the adapter.

Every endpoint but the health check is `POST` with a JSON object; the answer is
`{"ok": true, ...}` or `{"ok": false, "error": "<code>"}` with a matching HTTP
status. Request bodies (passwords, codes, session secrets) are never logged.

  GET  /auth/health                                        -> service, directory (off | ready | invalid)
  POST /auth/login          {username, password, client?}  -> step, challenge[, totp_secret, otpauth_uri]
  POST /auth/login/totp     {challenge, code, client?}     -> session, session_id, expires_at, user
  POST /auth/me             {session, app?}                -> user, member, apps, password_change_required, password_min_length[, vvs_link]
  POST /auth/token          {session, app?}                -> token, expires_at, user
  POST /auth/password       {session, current_password, new_password, client?}
  POST /auth/logout         {session, client?}
  POST /auth/admin/users                {session}
  POST /auth/admin/users/create         {session, username, password, display_name?, roles?, groups?, drives?, temporary?}
  POST /auth/admin/users/update         {session, username, display_name?, roles?, groups?, drives?, status?}
  POST /auth/admin/users/delete         {session, username}
  POST /auth/admin/users/reset-totp     {session, username}
  POST /auth/admin/users/unlock         {session, username}
  POST /auth/admin/users/reset-password {session, username, password, temporary?}
  POST /auth/admin/users/grant          {session, username, roles?, drives?}  (an existing account joins the app)
  POST /auth/admin/users/revoke         {session, username}                   (the account leaves the app)
  POST /auth/admin/users/unlink         {session, username}                   (removes a ViVeSecBox link)
  POST /auth/admin/events               {session, limit?, username?, before?}
  POST /auth/admin/system               {session}  -> now, clock (kernel sync), directory state
  POST /auth/admin/directory            {session}  -> settings (no secrets), map, map_version
  POST /auth/admin/directory/map        {session, map, base}  (base = the map_version read)
  POST /auth/admin/directory/check      {session, username?}
  POST /auth/tunnel/token   {vvs_user, vvs_session?, owner?, client?, app?} -> token, expires_at, user, app, apps
  POST /auth/viveflow/launch {session, client?}            -> path, port, expires_in, username (ViveFlow, viveflow.py)
  POST /auth/viveflow/launch {vvs_user, client?}           -> the same for a ViVeSecBox user (tunnel key as well)
  POST /auth/link/start     {session, app, client?}        -> code, expires_at
  POST /auth/link/remove    {session, app, client?}
  POST /auth/link/preview   {vvs_user, code, app}          -> username, display_name   (link key)
  POST /auth/link/confirm   {vvs_user, code, app, client?} -> username, display_name   (link key)
  POST /auth/link/rooms     {vvs_user, app}                -> username, drives         (link key)
  POST /auth/link/account   {vvs_user, app, owner?, client?} -> username, display_name, roles, groups, drives (link key)
  POST /auth/link/principal {username, app}                -> username, state, roles, groups, drives, vvs_user (link key)

Apps (P3): `app` names the app of the box the call is about (AUTH_APPS; none
= main). Every `/auth/admin/*` call needs the admin role in that app and sees
that app's members only; the directory calls belong to main.

`client` is the browser's address as the web UI server saw it; it feeds the
per-client throttle and the event log. A refusal of an administrative call may
carry a `message` for the administrator (what is wrong with a group map).

`/auth/tunnel/token` exists only with AUTH_TUNNEL_KEY_FILE (tunnel.py) and
needs that key as well (`X-Auth-Tunnel-Key`): its one caller is the tunnel
gateway, so the web UI server's key alone cannot mint tokens without a session.
The same two keys let the gateway make the `/auth/admin/*` calls with
`{vvs_user, app?, ...}` instead of `session`: the actor is then the local user
that ViVeSecBox identity is mapped to, and it must hold the admin role in `app`.
A tunnel token for another app than main (P4: the app switcher in the tunnel)
needs the mapped user to be a member of it; only main creates tunnel users.
`apps`: the configured apps the account belongs to (the switcher's list).

The `/auth/link/preview|confirm|rooms|account|principal` calls take the link key
(`X-Auth-Link-Key`, AUTH_LINK_KEY_FILE) instead of the service key: their one
caller is the paired adapter, on behalf of the ViVeSecBox user its mTLS
channel names. Without the key file they do not exist. `account` is that
user's local account (the tunnel map; created like the tunnel does); the link
codes (`start`, `preview`, `confirm`) answer `link_codes_off` (403) unless
AUTH_LINK_CODES=on. `principal` is a local account's state, roles and rooms in
the paired app without a session: the adapter checks a web account's scheduled
task with it at every run (unknown: 404 `user_not_found`). With the principal
key (AUTH_PRINCIPAL_KEY_FILE, sent in the same header) an adapter of an app of
AUTH_PRINCIPAL_APPS (the Matrix, main) asks `principal` for its own app's
accounts -- its scheduled runs -- and nothing else. The paired adapter makes the `/auth/admin/*` calls of a
paired app with the link key alone and `{vvs_user, app, ...}`: the actor is
that identity's account, which must hold the admin role in `app`.

A directory user's login or session answers `directory_unavailable` (503)
when Active Directory cannot be asked (E27 S6, `directory.py`); password,
role and room changes of a directory user answer `managed_by_directory`.
"""
import hmac
import json
import os
import socket
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import auth  # noqa: E402
import config  # noqa: E402
import store as store_module  # noqa: E402
import tokens  # noqa: E402
import viveflow  # noqa: E402

KEY_HEADER = "X-Auth-Service-Key"
TUNNEL_KEY_HEADER = "X-Auth-Tunnel-Key"
TUNNEL_PATH = "/auth/tunnel/token"
VIVEFLOW_PATH = "/auth/viveflow/launch"
LINK_KEY_HEADER = "X-Auth-Link-Key"
MAX_BODY_BYTES = 64 * 1024
MAX_CLIENT_LENGTH = 64
REQUEST_TIMEOUT_SECONDS = 30


def _admin(handler, main_only=False):
    def route(authenticator, body, client, tunnel=False, link=False):
        # Through the tunnel gateway (both keys checked in do_POST) the caller is
        # the Matrix administrator its ViVeSecBox identity is mapped to; a
        # `session` in such a body is ignored, and a `vvs_user` in a web call is
        # never read. With the link key (the paired adapter, on behalf of the
        # ViVeSecBox user of its mTLS channel) likewise, in a paired app only.
        if tunnel or link:
            app = authenticator._paired_app(body.get("app")) if link else authenticator._app(body.get("app"))
            actor = authenticator.tunnel_admin_actor(body.get("vvs_user"), client, app)
        else:
            app = authenticator._app(body.get("app"))
            actor = authenticator.admin_actor(body.get("session"), app)
        if main_only and app != auth.MAIN_APP:
            raise auth.AuthError("forbidden", 403)
        return handler(authenticator, body, client, actor, app)
    route.admin = True
    return route


def _flag(body, name, default):
    value = body.get(name, default)
    if not isinstance(value, bool):
        raise auth.AuthError("invalid_" + name, 400)
    return value


def _int(body, name, default=None):
    value = body.get(name, default)
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise auth.AuthError("invalid_" + name, 400)
    return value


def _viveflow_launch(authenticator, body, client, tunnel=False, link=False):
    if tunnel:
        return authenticator.viveflow_tunnel_launch(body.get("vvs_user"), client)
    return authenticator.viveflow_launch(body.get("session"), client)


def _users(authenticator, body, client, actor, app):
    result = {"users": authenticator.list_users(app, actor)}
    if authenticator.viveflow:
        # Roles the box knows beyond the built-in ones, for the page's role picker.
        result["extra_roles"] = list(viveflow.ROLES)
    return result


ROUTES = {
    "/auth/login": lambda a, b, c: a.login(b.get("username"), b.get("password"), c),
    "/auth/login/totp": lambda a, b, c: a.complete_login(b.get("challenge"), b.get("code"), c),
    "/auth/me": lambda a, b, c: a.me(b.get("session"), b.get("app")),
    "/auth/token": lambda a, b, c: a.issue_token(b.get("session"), b.get("app")),
    "/auth/password": lambda a, b, c: a.change_password(
        b.get("session"), b.get("current_password"), b.get("new_password"), c),
    "/auth/logout": lambda a, b, c: a.logout(b.get("session"), c),
    "/auth/link/start": lambda a, b, c: a.link_start(b.get("session"), b.get("app"), c),
    "/auth/link/remove": lambda a, b, c: a.link_remove(b.get("session"), b.get("app"), c),
    VIVEFLOW_PATH: _viveflow_launch,
    "/auth/admin/users": _admin(_users),
    "/auth/admin/users/create": _admin(lambda a, b, c, actor, app: {"user": a.create_user(
        actor, b.get("username"), b.get("password"), b.get("display_name"),
        b.get("roles") or [], b.get("groups") or [], b.get("drives") or [],
        _flag(b, "temporary", True), c, app=app)}),
    "/auth/admin/users/update": _admin(lambda a, b, c, actor, app: {"user": a.update_user(
        actor, b.get("username"), b.get("display_name"), b.get("roles"), b.get("groups"),
        b.get("drives"), b.get("status"), c, app=app)}),
    "/auth/admin/users/delete": _admin(lambda a, b, c, actor, app: a.delete_user(
        actor, b.get("username"), c, app=app)),
    "/auth/admin/users/reset-totp": _admin(lambda a, b, c, actor, app: {"user": a.reset_totp(
        actor, b.get("username"), c, app=app)}),
    "/auth/admin/users/unlock": _admin(lambda a, b, c, actor, app: {"user": a.unlock(
        actor, b.get("username"), c, app=app)}),
    "/auth/admin/users/reset-password": _admin(lambda a, b, c, actor, app: {"user": a.reset_password(
        actor, b.get("username"), b.get("password"), _flag(b, "temporary", True), c, app=app)}),
    "/auth/admin/users/grant": _admin(lambda a, b, c, actor, app: {"user": a.grant_user(
        actor, b.get("username"), b.get("roles") or [], b.get("drives") or [], c, app=app)}),
    "/auth/admin/users/revoke": _admin(lambda a, b, c, actor, app: a.revoke_user(
        actor, b.get("username"), c, app=app)),
    "/auth/admin/users/unlink": _admin(lambda a, b, c, actor, app: {"user": a.unlink_user(
        actor, b.get("username"), c, app=app)}),
    "/auth/admin/events": _admin(lambda a, b, c, actor, app: {"events": a.list_events(
        _int(b, "limit", 200), b.get("username"), _int(b, "before"), app)}),
    "/auth/admin/system": _admin(lambda a, b, c, actor, app: a.system()),
    "/auth/admin/directory": _admin(lambda a, b, c, actor, app: {"directory": a.directory_info()},
                                    main_only=True),
    "/auth/admin/directory/map": _admin(lambda a, b, c, actor, app: {"directory": a.set_group_map(
        actor, b.get("map"), b.get("base"), c)}, main_only=True),
    "/auth/admin/directory/check": _admin(lambda a, b, c, actor, app: {"check": a.directory_check(
        actor, b.get("username"), c)}, main_only=True),
}
# The paired adapter's calls (link key, not the service key).
LINK_ROUTES = {
    "/auth/link/preview": lambda a, b, c: a.link_preview(b.get("vvs_user"), b.get("code"), b.get("app")),
    "/auth/link/confirm": lambda a, b, c: a.link_confirm(b.get("vvs_user"), b.get("code"), b.get("app"), c),
    "/auth/link/rooms": lambda a, b, c: a.link_rooms(b.get("vvs_user"), b.get("app")),
    "/auth/link/account": lambda a, b, c: a.link_account(b.get("vvs_user"), b.get("app"),
                                                         b.get("owner", False), c),
    "/auth/link/principal": lambda a, b, c: a.link_principal(b.get("username"), b.get("app")),
}
PRINCIPAL_PATH = "/auth/link/principal"


def _principal_route(authenticator, body, client):
    """/auth/link/principal with the principal key: an app of AUTH_PRINCIPAL_APPS."""
    return authenticator.link_principal(body.get("username"), body.get("app"), principal_key=True)


def _tunnel_token(authenticator, body, client):
    return authenticator.issue_tunnel_token(body.get("vvs_user"), body.get("vvs_session"), client,
                                            owner=body.get("owner", False), app=body.get("app"))


class Handler(BaseHTTPRequestHandler):
    server_version = "aibox-auth"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    timeout = REQUEST_TIMEOUT_SECONDS

    def log_message(self, fmt, *args):
        sys.stderr.write("[auth] %s %s\n" % (self.address_string(), fmt % args))

    def _send(self, status, payload, close=False):
        data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if close:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(data)

    def _authorised(self):
        presented = (self.headers.get(KEY_HEADER) or "").strip().encode("utf-8")
        return bool(presented) and hmac.compare_digest(presented, self.server.service_key)

    def _link_authorised(self):
        presented = (self.headers.get(LINK_KEY_HEADER) or "").strip().encode("utf-8")
        return self.server.link_key is not None and bool(presented) \
            and hmac.compare_digest(presented, self.server.link_key)

    def _principal_authorised(self):
        """The principal key (AUTH_PRINCIPAL_KEY_FILE), on /auth/link/principal only."""
        presented = (self.headers.get(LINK_KEY_HEADER) or "").strip().encode("utf-8")
        return self.path == PRINCIPAL_PATH and self.server.principal_key is not None \
            and bool(presented) and hmac.compare_digest(presented, self.server.principal_key) \
            and not self._link_authorised()

    def _tunnel_authorised(self):
        presented = (self.headers.get(TUNNEL_KEY_HEADER) or "").strip().encode("utf-8")
        return bool(presented) and hmac.compare_digest(presented, self.server.tunnel_key)

    def do_GET(self):
        if self.path == "/auth/health":
            self._send(200, {"ok": True, "service": "auth",
                             "directory": self.server.authenticator.directory.state})
        else:
            self._send(404, {"ok": False, "error": "not_found"})

    def do_POST(self):
        via_principal = self._principal_authorised()
        link_route = None if via_principal else LINK_ROUTES.get(self.path)
        # An administrative call with the link key and without the service key
        # is the paired adapter's (its ViVeSecBox user administers the app).
        via_link = link_route is None and getattr(ROUTES.get(self.path), "admin", False) \
            and self.headers.get(LINK_KEY_HEADER) is not None and self.headers.get(KEY_HEADER) is None
        if via_principal:
            pass
        elif link_route is not None or via_link:
            if self.server.link_key is None:
                self._send(404, {"ok": False, "error": "not_found"})
                return
            if not self._link_authorised():
                self._send(401, {"ok": False, "error": "link_key"}, close=True)
                return
        elif not self._authorised():
            self._send(401, {"ok": False, "error": "service_key"}, close=True)
            return
        try:
            length = int(self.headers.get("Content-Length") or "")
        except ValueError:
            self._send(411, {"ok": False, "error": "length_required"}, close=True)
            return
        if length < 0 or length > MAX_BODY_BYTES:
            self._send(413, {"ok": False, "error": "body_too_large"}, close=True)
            return
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            body = None
        if not isinstance(body, dict):
            self._send(400, {"ok": False, "error": "bad_request"})
            return
        via_tunnel = False
        if via_principal:
            route = _principal_route
        elif link_route is not None:
            route = link_route
        elif via_link:
            route = ROUTES[self.path]
        elif self.path == TUNNEL_PATH:
            if self.server.tunnel_key is None:
                self._send(404, {"ok": False, "error": "not_found"})
                return
            if not self._tunnel_authorised():
                self._send(401, {"ok": False, "error": "tunnel_key"}, close=True)
                return
            route = _tunnel_token
        else:
            route = ROUTES.get(self.path)
            if (getattr(route, "admin", False) or self.path == VIVEFLOW_PATH) \
                    and self.headers.get(TUNNEL_KEY_HEADER) is not None:
                if self.server.tunnel_key is None:
                    self._send(404, {"ok": False, "error": "not_found"})
                    return
                if not self._tunnel_authorised():
                    self._send(401, {"ok": False, "error": "tunnel_key"}, close=True)
                    return
                via_tunnel = True
        if route is None:
            self._send(404, {"ok": False, "error": "not_found"})
            return
        client = body.get("client")
        client = client.strip()[:MAX_CLIENT_LENGTH] if isinstance(client, str) else ""
        try:
            if via_tunnel:
                result = route(self.server.authenticator, body, client, tunnel=True)
            elif via_link:
                result = route(self.server.authenticator, body, client, link=True)
            else:
                result = route(self.server.authenticator, body, client)
        except auth.AuthError as e:
            answer = {"ok": False, "error": e.code}
            if e.detail and self.path.startswith("/auth/admin/"):
                answer["message"] = str(e.detail)[:500]
            self._send(e.status, answer)
            return
        except Exception:  # noqa: BLE001 - the details go to the log, not to the caller
            sys.stderr.write("[auth] error in %s\n%s" % (self.path, traceback.format_exc()))
            self._send(500, {"ok": False, "error": "internal"})
            return
        self._send(200, dict({"ok": True}, **(result or {})))

    def _not_allowed(self):
        self._send(405, {"ok": False, "error": "method_not_allowed"}, close=True)

    do_PUT = do_DELETE = do_PATCH = _not_allowed


class AuthServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, authenticator, service_key, tunnel_key=None, link_key=None,
                 principal_key=None):
        self.authenticator = authenticator
        self.service_key = service_key
        self.tunnel_key = tunnel_key
        self.link_key = link_key
        self.principal_key = principal_key
        if ":" in address[0]:
            self.address_family = socket.AF_INET6
        super().__init__(address, Handler)


def open_service(settings):
    """The authenticator for `settings`, or tokens.KeyFileError when the key
    files are missing (run `manage.py init` first)."""
    jwt_secret = tokens.read_key(settings.jwt_secret_file, "token signing key")
    viveflow_key = None
    if settings.viveflow_url:
        try:
            viveflow_key = tokens.read_key(settings.viveflow_key_file, "ViveFlow integration key")
        except tokens.KeyFileError as e:
            sys.stderr.write("[auth] ViveFlow sign-in off: %s\n" % e)
    return auth.Authenticator(store_module.Store(settings.db_path), settings, jwt_secret, viveflow_key=viveflow_key)


def tunnel_key(settings, warn):
    """The tunnel gateway's key, or None (tunnel sign-in off). A configured but
    unusable key file turns the tunnel off rather than stopping the service."""
    if not settings.tunnel_key_file:
        return None
    try:
        return tokens.read_key(settings.tunnel_key_file, "tunnel key")
    except tokens.KeyFileError as e:
        warn("tunnel sign-in off: %s" % e)
        return None


def link_key(settings, warn):
    """The paired adapter's key, or None (no ViVeSecBox links). Like the tunnel
    key, an unusable file turns the links off."""
    if not settings.link_key_file:
        return None
    if not settings.paired_apps:
        warn("AUTH_LINK_KEY_FILE without AUTH_PAIRED_APPS: ViVeSecBox links off")
        return None
    try:
        return tokens.read_key(settings.link_key_file, "link key")
    except tokens.KeyFileError as e:
        warn("ViVeSecBox links off: %s" % e)
        return None


def principal_key(settings, warn):
    """The key an adapter of AUTH_PRINCIPAL_APPS asks /auth/link/principal with (its
    scheduled runs), or None. An unusable file turns the call off (no run gets rights)."""
    if not settings.principal_key_file:
        return None
    if not settings.principal_apps:
        warn("AUTH_PRINCIPAL_KEY_FILE without AUTH_PRINCIPAL_APPS: principal calls off")
        return None
    try:
        return tokens.read_key(settings.principal_key_file, "principal key")
    except tokens.KeyFileError as e:
        warn("principal calls off: %s" % e)
        return None


def main():
    warn = lambda message: sys.stderr.write("[auth] %s\n" % message)  # noqa: E731
    try:
        settings = config.Settings.from_env()
        service_key = tokens.read_key(settings.service_key_file, "service key")
        authenticator = open_service(settings)
        server = AuthServer((settings.host, settings.port), authenticator, service_key,
                            tunnel_key(settings, warn), link_key(settings, warn),
                            principal_key(settings, warn))
    except (config.ConfigError, tokens.KeyFileError, OSError) as e:
        sys.stderr.write("[auth] not starting: %s\n" % e)
        return 2
    sys.stderr.write("[auth] listening on %s:%d (apps %s, tunnel sign-in %s, ViVeSecBox links %s, "
                     "principal calls %s)\n"
                     % (settings.host, settings.port, ",".join(settings.apps),
                        "on" if server.tunnel_key else "off", "on" if server.link_key else "off",
                        ",".join(settings.principal_apps) if server.principal_key else "off"))
    if authenticator.viveflow:
        sys.stderr.write("[auth] ViveFlow sign-in on (%s)\n" % settings.viveflow_url)
        threading.Thread(target=authenticator.viveflow.run, args=(threading.Event(),), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
