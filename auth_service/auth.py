"""Login, sessions and identity tokens of a standalone box (E27 S3).

A login takes two steps:

1. `login(username, password)` checks the password and opens a short-lived
   challenge. A user with a TOTP secret is asked for a code (`step: totp`); a
   user without one -- first login, or after an administrator reset -- gets a
   fresh secret to enrol (`step: enroll`, with the otpauth:// URI for the QR
   code). There is no password-only login.
2. `complete_login(challenge, code)` checks the code and opens a session. The
   session secret goes into the browser cookie (set by the web UI server); its
   public handle is the `sid` claim.

With a session the web UI server asks `issue_token` for a short-lived HS256
JWT carrying the user's `sub`, `upn`, `groups`, `roles` and `drives`; the
adapter verifies it (ADAPTER_IDENTITY_MODE=require). Tokens are minted from the
current user record, so a change of roles or drives applies at the next token.

Failures: an unknown user, a wrong password and a locked account all answer
`invalid_credentials` after the same scrypt work, so neither the answer nor its
timing tells which usernames exist. Wrong passwords and wrong codes count
towards the account lockout; every failure also counts towards the client
throttle (password spraying across accounts from one machine).

Directory users (E27 S6, `directory.py`): a name that is not a local user is
looked up in Active Directory when it is configured. The directory checks the
password; the box keeps a `source = "ldap"` record for the TOTP secret, the
lockout and the sessions, with the groups, roles and rooms the group map gives.
A local user always wins: a directory account cannot take over a local name.
The record is refreshed from the directory while sessions run; see
`_directory_user`.

Apps (P3): one account can belong to the Matrix AI (`main`) and to further apps
(AUTH_APPS, e.g. the Office AI). Roles and rooms are per app (store.py); a
token is minted for one app only (its own audience) and only for a member. An
administrator of an app manages that app's members, roles and rooms; what
belongs to the account itself -- password, 2FA, lock, status, deletion, name,
groups -- needs the admin role in every app of the account (`account_level`).
The directory and its group map belong to `main`.

ViVeSecBox link (paired apps, AUTH_PAIRED_APPS): a local account reaches the
drives of the ViVeSecBox user it is linked to. The local user asks for a short
code (`link_start`); the ViVeSecBox user, signed in on the ViVeSecBox, types it
into the AI opened from there, sees whose account it is (`link_preview`) and
approves (`link_confirm`). Only the paired adapter (AUTH_LINK_KEY_FILE) makes
those calls. An administrator may remove a link but never make one; resetting
a user's password or 2FA removes it too, so a reset cannot hand someone else's
drives to the administrator. The link is also the tunnel map entry of that
ViVeSecBox user (tunnel.py): it signs in to the Matrix as the linked account.
"""
import collections
import json
import re
import secrets
import threading
import time

import clock as clock_module
import directory as directory_module
import passwords
import store as store_module
import tokens
import totp
import tunnel
import viveflow as viveflow_module

ADMIN_ROLE = "admin"
MAIN_APP = store_module.MAIN_APP
STATUSES = ("active", "suspended")
# Link codes: no 0/O, 1/I; 8 characters = 40 bits.
LINK_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
LINK_CODE_LENGTH = 8
# Wrong link codes: per ViVeSecBox user, and for the whole box.
LINK_MAX_FAILURES, LINK_MAX_FAILURES_BOX, LINK_WINDOW_SECONDS = 5, 50, 900
LOCAL, DIRECTORY = "local", "ldap"
# A failed directory refresh is not retried for this long, so an outage does
# not turn every request into a connection attempt.
DIRECTORY_RETRY_SECONDS = 30
USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._@-]{0,63}$")
ROLE_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
GROUP_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.@-]{0,127}$")
MAX_LIST_ITEMS = 64
MAX_DISPLAY_NAME = 128
MAX_CLIENTS_TRACKED = 10000
# After these ViveFlow's accounts are compared at once (viveflow.py).
ACCOUNT_EVENTS = frozenset(("user_created", "user_updated", "user_deleted", "user_granted", "user_revoked",
                            "tunnel_user_created", "tunnel_owner_admin", "directory_user_updated",
                            "directory_access_ended", "group_map_updated"))


class AuthError(Exception):
    """A refused request. `code` is the stable error name for the caller;
    `detail` an optional explanation for an administrator (never a secret)."""

    def __init__(self, code, status=401, detail=None):
        super().__init__(code)
        self.code = code
        self.status = status
        self.detail = detail


def invalid_credentials():
    return AuthError("invalid_credentials", 401)


def normalize_username(raw):
    if not isinstance(raw, str):
        return None
    name = raw.strip().lower()
    return name if USERNAME_RE.match(name) else None


def _items(raw, pattern, field, lower):
    if raw is None:
        return []
    if not isinstance(raw, (list, tuple)) or len(raw) > MAX_LIST_ITEMS:
        raise AuthError("invalid_" + field, 400)
    result = []
    for item in raw:
        if not isinstance(item, str):
            raise AuthError("invalid_" + field, 400)
        item = item.strip().lower() if lower else item.strip()
        if not pattern.match(item):
            raise AuthError("invalid_" + field, 400)
        if item not in result:
            result.append(item)
    return result


def normalize_drive(raw):
    """An absolute drive path with a trailing slash. The adapter decides
    whether it lies under its drive prefix; this only rejects malformed and
    escaping paths."""
    if not isinstance(raw, str):
        raise AuthError("invalid_drives", 400)
    path = raw.strip()
    if not path.startswith("/") or "\\" in path or len(path) > 512 \
            or any(ord(char) < 32 or ord(char) == 127 for char in path):
        raise AuthError("invalid_drives", 400)
    parts = [part for part in path.split("/") if part]
    if not parts or any(part in (".", "..") for part in parts):
        raise AuthError("invalid_drives", 400)
    return "/" + "/".join(parts) + "/"


def normalize_drives(raw):
    if raw is None:
        return []
    if not isinstance(raw, (list, tuple)) or len(raw) > MAX_LIST_ITEMS:
        raise AuthError("invalid_drives", 400)
    result = []
    for item in raw:
        drive = normalize_drive(item)
        if drive not in result:
            result.append(drive)
    return result


def normalize_display_name(raw):
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise AuthError("invalid_display_name", 400)
    name = raw.strip()
    if len(name) > MAX_DISPLAY_NAME or any(ord(char) < 32 or ord(char) == 127 for char in name):
        raise AuthError("invalid_display_name", 400)
    return name


def normalize_link_code(raw):
    """A typed link code without spaces and dashes, upper case; None when it
    cannot be one."""
    if not isinstance(raw, str) or len(raw) > 32:
        return None
    code = "".join(char for char in raw.upper() if char not in " -")
    if len(code) != LINK_CODE_LENGTH or any(char not in LINK_ALPHABET for char in code):
        return None
    return code


class ClientThrottle:
    """Failed attempts per client address in a sliding window, in memory."""

    def __init__(self, max_failures, window_seconds, clock):
        self.max_failures = max_failures
        self.window = window_seconds
        self.clock = clock
        self._failures = collections.OrderedDict()
        self._lock = threading.Lock()

    def _recent(self, client, now):
        times = self._failures.get(client)
        if times is None:
            return None
        while times and times[0] <= now - self.window:
            times.popleft()
        if not times:
            del self._failures[client]
            return None
        return times

    def blocked(self, client):
        if not client:
            return False
        with self._lock:
            times = self._recent(client, self.clock())
            return times is not None and len(times) >= self.max_failures

    def failure(self, client):
        if not client:
            return
        with self._lock:
            now = self.clock()
            times = self._recent(client, now)
            if times is None:
                times = self._failures[client] = collections.deque()
            times.append(now)
            self._failures.move_to_end(client)
            while len(self._failures) > MAX_CLIENTS_TRACKED:
                self._failures.popitem(last=False)


def session_user(user):
    """What the web UI may know about the signed-in user (roles and rooms of
    the app asked about)."""
    return {"username": user["username"], "display_name": user["display_name"],
            "source": user["source"],
            "roles": list(user["roles"]), "groups": list(user["groups"]),
            "drives": list(user["drives"]), "apps": list(user.get("apps") or ()),
            "must_change_password": user["must_change_password"]}


def admin_user(user, now, vvs_link=None, vvs_users=()):
    """What an administrator sees about a user: never a secret. `vvs_users`:
    the ViVeSecBox identities the tunnel map signs in as this user."""
    return {"username": user["username"], "display_name": user["display_name"],
            "source": user["source"], "roles": list(user["roles"]),
            "groups": list(user["groups"]), "drives": list(user["drives"]),
            "apps": list(user.get("apps") or ()), "vvs_link": vvs_link,
            "vvs_users": sorted(vvs_users),
            "status": user["status"], "totp_enrolled": bool(user["totp_secret"]),
            "must_change_password": user["must_change_password"],
            "locked": user["locked_until"] > now,
            "locked_until": user["locked_until"] if user["locked_until"] > now else None,
            "created_at": user["created_at"], "password_changed_at": user["password_changed_at"],
            "last_login_at": user["last_login_at"],
            "directory_synced_at": user.get("directory_synced_at")}


class Authenticator:
    def __init__(self, store, settings, jwt_secret, clock=time.time, directory=None, viveflow_key=None):
        if not isinstance(jwt_secret, bytes) or len(jwt_secret) < tokens.MIN_SECRET_BYTES:
            raise ValueError("the token signing key must be at least %d bytes" % tokens.MIN_SECRET_BYTES)
        self.store = store
        self.settings = settings
        self.jwt_secret = jwt_secret
        self.clock = clock
        self.throttle = ClientThrottle(settings.client_max_failures,
                                       settings.client_window_seconds, clock)
        self.directory = directory if directory is not None else directory_module.Directory(settings)
        # Wrong directory passwords of names without a record on the box yet:
        # without this only the per-client throttle would stop guessing (and
        # locking the account in AD) from many addresses.
        self.directory_guesses = ClientThrottle(settings.lockout_threshold, settings.lockout_seconds, clock)
        self._refresh_lock = threading.Lock()
        self._refreshing = set()
        self._retry_at = {}
        self._map_lock = threading.Lock()
        self.kernel_clock = clock_module.kernel_sync
        self.tunnel_map = tunnel.TunnelMap(settings.tunnel_users_file, normalize_username)
        self._tunnel_lock = threading.Lock()
        self.link_guesses = ClientThrottle(LINK_MAX_FAILURES, LINK_WINDOW_SECONDS, clock)
        self.link_guesses_box = ClientThrottle(LINK_MAX_FAILURES_BOX, LINK_WINDOW_SECONDS, clock)
        self.viveflow = None
        if settings.viveflow_url and viveflow_key:
            self.viveflow = viveflow_module.Viveflow(
                store, viveflow_module.Client(settings.viveflow_url, viveflow_key.decode("ascii")),
                settings.viveflow_port, clock, self._directory_user)

    # -- helpers ---------------------------------------------------------------
    def _event(self, event, username="", actor="", client="", detail="", app=""):
        self.store.add_event(self.clock(), event, username, actor, client, detail, app)
        if self.viveflow and event in ACCOUNT_EVENTS:
            self.viveflow.wake()

    def _end_viveflow(self, username):
        if self.viveflow:
            self.viveflow.end_sessions(username)

    def _app(self, app):
        """A configured app; none named means main."""
        if app is None or app == "":
            return MAIN_APP
        if not isinstance(app, str) or app not in self.settings.apps:
            raise AuthError("unknown_app", 400)
        return app

    def _paired_app(self, app):
        app = self._app(app)
        if app not in self.settings.paired_apps:
            raise AuthError("not_paired", 404)
        return app

    def _account_level(self, actor, user, root):
        """A change of the account itself (password, 2FA, lock, status,
        deletion, name, groups) reaches every app of it: only an administrator
        of each may make it. `root`: the box's shell (manage.py)."""
        if root:
            return
        grants = self.store.user_grants(actor)
        missing = [app for app in user["apps"] if ADMIN_ROLE not in grants.get(app, ())]
        if missing:
            raise AuthError("account_level", 403,
                            "this account also belongs to: %s" % ", ".join(sorted(missing)))

    def _active_link(self, username):
        """The ViVeSecBox user `username` is linked to, or None. The link holds
        only while the tunnel map still maps that ViVeSecBox user to it: an
        administrator changing the map ends it."""
        row = self.store.link_of(username=username)
        if row is None or self.tunnel_map.username_for(row["vvs_user"]) != username:
            return None
        return row["vvs_user"]

    def _drop_link(self, username, actor, client, reason, row=None):
        """Remove the link of `username` (and the map entry it wrote). `row`:
        the link of a user deleted already (the store dropped the row with it)."""
        with self._tunnel_lock:
            if row is None:
                row = self.store.delete_link(username=username)
            if row is None:
                return None
            mapping = self.tunnel_map.mapping()
            if row["own_map"] and not self.tunnel_map.problem and mapping.get(row["vvs_user"]) == username:
                del mapping[row["vvs_user"]]
                tunnel.write_map(self.settings.tunnel_users_file, mapping)
        self._event("vvs_unlinked", username, actor=actor, client=client, app=row["app"],
                    detail="VVS-User %s: %s" % (row["vvs_user"], reason))
        return row["vvs_user"]

    def _user_failure(self, user, client, reason):
        """Count a failed factor against the account. True when it locked it."""
        self.throttle.failure(client)
        now = self.clock()
        locked = self.store.add_failure(user["username"], self.settings.lockout_threshold,
                                        now + self.settings.lockout_seconds)
        self._event("login_failed", user["username"], client=client, detail=reason)
        if locked:
            self._event("account_locked", user["username"], client=client, detail=reason)
        return locked

    def _check_throttle(self, client):
        if self.throttle.blocked(client):
            self._event("client_throttled", client=client)
            raise AuthError("too_many_attempts", 429)

    def _session(self, secret, app=MAIN_APP):
        if not isinstance(secret, str) or not secret:
            raise AuthError("session_invalid")
        now = self.clock()
        session = self.store.get_session(secret)
        if session is None:
            raise AuthError("session_invalid")
        if session["expires_at"] <= now or session["last_seen"] <= now - self.settings.session_idle_seconds:
            self.store.delete_session(session["id"])
            raise AuthError("session_invalid")
        user = self.store.get_user(session["username"], app)
        if user is None or user["status"] != "active" or not user["totp_secret"]:
            self.store.delete_session(session["id"])
            raise AuthError("session_invalid")
        if user["source"] == DIRECTORY:
            user = self._directory_user(user, app)
        return session, user

    def _directory_user(self, user, app=MAIN_APP):
        """The directory user's record, refreshed from the directory every
        AUTH_LDAP_REFRESH_SECONDS. A user the directory no longer lets in
        loses every session at once. While the directory cannot be reached the
        last answer stays valid for AUTH_LDAP_MAX_STALE_SECONDS after it was
        read; after that the request fails closed (503) until it answers."""
        now = self.clock()
        name = user["username"]
        synced = user.get("directory_synced_at") or 0
        if now - synced < self.settings.ldap_refresh_seconds:
            return user
        stale = now - synced >= self.settings.ldap_max_stale_seconds
        with self._refresh_lock:
            busy = name in self._refreshing or self._retry_at.get(name, 0) > now
            if not busy:
                self._refreshing.add(name)
        if busy:
            # Another request is asking the directory, or it just failed.
            if stale:
                raise AuthError("directory_unavailable", 503)
            return user
        try:
            if self.directory.state == "off":
                raise directory_module.Refused("directory_off")
            found = self.directory.lookup(name)
        except directory_module.Unavailable as e:
            with self._refresh_lock:
                self._retry_at[name] = now + DIRECTORY_RETRY_SECONDS
            if stale:
                self._event("directory_unavailable", name, detail="refresh: " + e.reason)
                raise AuthError("directory_unavailable", 503)
            return user
        except directory_module.Refused as e:
            ended = self.store.delete_user_sessions(name)
            self._event("directory_access_ended", name, detail="%s, sessions ended: %d" % (e.reason, ended))
            raise AuthError("session_invalid")
        finally:
            with self._refresh_lock:
                self._refreshing.discard(name)
        with self._refresh_lock:
            self._retry_at.pop(name, None)
        before = self.store.get_user(name)
        self.store.update_user(name, now, directory_synced_at=now, **found.fields())
        if before is not None and (found.roles, found.drives) != (before["roles"], before["drives"]):
            self._event("directory_user_updated", name, detail="roles=%s" % ",".join(found.roles))
        return self.store.get_user(name, app)

    def _require_user(self, username, app=MAIN_APP):
        name = normalize_username(username)
        user = self.store.get_user(name, app) if name else None
        if user is None:
            raise AuthError("user_not_found", 404)
        return user

    def _require_member(self, username, app):
        """A member of `app`; anyone else is unknown to that app's administrator."""
        user = self._require_user(username, app)
        if not user["member"]:
            raise AuthError("user_not_found", 404)
        return user

    # -- login -----------------------------------------------------------------
    def login(self, username, password, client=""):
        now = self.clock()
        self.store.purge_expired(now, self.settings.session_idle_seconds)
        self._check_throttle(client)
        name = normalize_username(username)
        user = self.store.get_user(name) if name else None
        if name and (user["source"] == DIRECTORY if user else self.directory.state != "off"):
            return self._directory_login(name, user, password, client, now)
        if user is None or user["source"] != LOCAL or not user["password_hash"]:
            passwords.burn(password)
            self.throttle.failure(client)
            # The typed name is not logged: users sometimes type the password
            # into the username field.
            self._event("login_failed", client=client, detail="unknown_user")
            raise invalid_credentials()
        if user["locked_until"] > now:
            # The password is not checked while locked, or the lockout would
            # still let an attacker test guesses.
            passwords.burn(password)
            self.throttle.failure(client)
            self._event("login_failed", name, client=client, detail="locked")
            raise invalid_credentials()
        if not passwords.verify_password(password, user["password_hash"]):
            self._user_failure(user, client, "bad_password")
            raise invalid_credentials()
        if user["status"] != "active":
            self._event("login_failed", name, client=client, detail="suspended")
            raise invalid_credentials()
        if passwords.needs_rehash(user["password_hash"]):
            self.store.update_user(name, now, password_hash=passwords.hash_password(password))
        return self._open_challenge(user, client, now)

    def _open_challenge(self, user, client, now):
        """The second login step for a user whose password was right."""
        name = user["username"]
        challenge = secrets.token_urlsafe(32)
        stage = "totp" if user["totp_secret"] else "enroll"
        pending = None if user["totp_secret"] else totp.new_secret()
        self.store.create_challenge(challenge, name, stage, pending,
                                    now + self.settings.challenge_seconds, client or "")
        self._event("login_password_ok", name, client=client, detail=stage)
        result = {"step": stage, "challenge": challenge,
                  "expires_in": self.settings.challenge_seconds}
        if pending:
            result["totp_secret"] = pending
            result["otpauth_uri"] = totp.provisioning_uri(pending, name, self.settings.totp_issuer)
        return result

    def _directory_login(self, name, user, password, client, now):
        """The password step of a directory user (`user`: the box's record, or
        None on the first login)."""
        if self.directory.state == "off":
            # The directory was switched off: its users cannot sign in.
            passwords.burn(password)
            self.throttle.failure(client)
            self._event("login_failed", name, client=client, detail="directory_off")
            raise invalid_credentials()
        if (user is not None and user["locked_until"] > now) \
                or (user is None and self.directory_guesses.blocked(name)):
            passwords.burn(password)
            self.throttle.failure(client)
            self._event("login_failed", name if user is not None else "", client=client, detail="locked")
            raise invalid_credentials()
        try:
            found = self.directory.authenticate(name, password)
        except directory_module.Refused as e:
            # Same work as a local refusal, so the timing tells nothing either.
            passwords.burn(password)
            if e.reason == "bad_password" and user is not None:
                self._user_failure(user, client, "directory_bad_password")
            else:
                self.throttle.failure(client)
                if e.reason == "bad_password":
                    self.directory_guesses.failure(name)
                self._event("login_failed", name if e.user_found else "", client=client,
                            detail="directory_" + e.reason)
            raise invalid_credentials()
        except directory_module.Unavailable as e:
            self._event("directory_unavailable", name if user is not None else "", client=client,
                        detail="login: " + e.reason)
            raise AuthError("directory_unavailable", 503)
        if user is None:
            if self.store.insert_user(name, now, source=DIRECTORY, must_change_password=False):
                self._event("directory_user_created", name, client=client,
                            detail="roles=%s" % ",".join(found.roles))
            user = self.store.get_user(name)
            if user is None or user["source"] != DIRECTORY:
                # A local user of this name was created in the meantime: it wins.
                self._event("login_failed", name, client=client, detail="directory_name_taken")
                raise invalid_credentials()
        self.store.update_user(name, now, directory_synced_at=now, **found.fields())
        user = self.store.get_user(name)
        if user["status"] != "active":
            self._event("login_failed", name, client=client, detail="suspended")
            raise invalid_credentials()
        return self._open_challenge(user, client, now)

    def complete_login(self, challenge, code, client=""):
        if not isinstance(challenge, str) or not challenge:
            raise AuthError("challenge_expired")
        self._check_throttle(client)
        now = self.clock()
        record = self.store.get_challenge(challenge)
        if record is None:
            raise AuthError("challenge_expired")
        if record["expires_at"] <= now:
            self.store.take_challenge(challenge)
            raise AuthError("challenge_expired")
        user = self.store.get_user(record["username"])
        if user is None or user["status"] != "active":
            self.store.take_challenge(challenge)
            raise AuthError("challenge_expired")
        if user["locked_until"] > now:
            self.store.take_challenge(challenge)
            raise AuthError("account_locked", 423)
        enrolling = record["stage"] == "enroll"
        # The account may have changed since the password step: enrolled by a
        # parallel login, or reset by an administrator.
        if enrolling == bool(user["totp_secret"]):
            self.store.take_challenge(challenge)
            raise AuthError("challenge_expired")
        if enrolling:
            secret, last_step = record["pending_secret"], None
        else:
            secret, last_step = user["totp_secret"], user["totp_last_step"]
        step = totp.match(secret, code, now, last_step)
        if step is None:
            self.store.count_challenge_attempt(challenge, self.settings.challenge_attempts)
            if self._user_failure(user, client, "bad_enrollment_code" if enrolling else "bad_totp"):
                raise AuthError("account_locked", 423)
            raise AuthError("invalid_code")
        if not self.store.take_challenge(challenge):
            raise AuthError("challenge_expired")
        name = user["username"]
        if enrolling:
            if not self.store.enroll_totp(name, secret, step, now):
                raise AuthError("challenge_expired")
            self._event("totp_enrolled", name, client=client)
        elif not self.store.accept_totp_step(name, step):
            self._user_failure(user, client, "totp_replay")
            raise AuthError("invalid_code")
        self.store.update_user(name, now, failed_count=0, last_login_at=now)
        session_id, secret_token = secrets.token_hex(16), secrets.token_urlsafe(32)
        expires_at = now + self.settings.session_max_seconds
        self.store.create_session(session_id, secret_token, name, now, expires_at, client or "")
        self._event("login_ok", name, client=client, detail="session " + session_id)
        user = self.store.get_user(name)
        return {"session": secret_token, "session_id": session_id, "expires_at": expires_at,
                "idle_seconds": self.settings.session_idle_seconds, "user": session_user(user),
                "password_change_required": user["must_change_password"]}

    # -- sessions --------------------------------------------------------------
    def me(self, session_secret, app=None):
        """The signed-in user as `app` sees it; `member` false: the account
        has no access to that app (the UI shows so instead of the app)."""
        app = self._app(app)
        session, user = self._session(session_secret, app)
        self.store.touch_session(session["id"], self.clock())
        result = {"user": session_user(user), "session_id": session["id"], "app": app,
                  "member": user["member"], "apps": self._member_apps(user),
                  "expires_at": session["expires_at"],
                  "password_change_required": user["must_change_password"],
                  "password_min_length": self.settings.password_min_length}
        if app in self.settings.paired_apps:
            result["vvs_link"] = self._active_link(user["username"])
        return result

    def issue_token(self, session_secret, app=None):
        app = self._app(app)
        session, user = self._session(session_secret, app)
        if user["must_change_password"]:
            raise AuthError("password_change_required", 403)
        if not user["member"]:
            raise AuthError("app_forbidden", 403)
        now = self.clock()
        self.store.touch_session(session["id"], now)
        issued = int(now)
        expires = int(min(now + self.settings.token_ttl_seconds, session["expires_at"]))
        if expires <= issued:
            raise AuthError("session_invalid")
        claims = {"iss": self.settings.jwt_issuer, "aud": self.settings.app_audience(app),
                  "app": app, "sub": user["username"], "upn": user["username"],
                  "name": user["display_name"], "groups": list(user["groups"]),
                  "roles": list(user["roles"]), "drives": list(user["drives"]),
                  "sid": session["id"], "iat": issued, "nbf": issued, "exp": expires,
                  "jti": secrets.token_hex(8)}
        if app in self.settings.paired_apps:
            linked = self._active_link(user["username"])
            if linked:
                claims["vvs_user"] = linked
        return {"token": tokens.sign_hs256(claims, self.jwt_secret), "expires_at": expires,
                "user": session_user(user)}

    def _member_apps(self, user):
        """The configured apps the account belongs to, main first, and ViveFlow when it may use it."""
        apps = [app for app in self.settings.apps if app in user["apps"]]
        if self.viveflow and self.viveflow.role_of(user["username"]):
            apps.append(viveflow_module.APP)
        return apps

    def issue_tunnel_token(self, vvs_user, vvs_session=None, client="", owner=False, app=None):
        """An identity token for the user a ViVeSecBox identity is mapped to
        (tunnel.py). Only the tunnel gateway calls this, with its own key.
        `owner`: the ViVeSecBox marked the request as its owner's
        (VVS-Permissions: owner); with AUTH_TUNNEL_OWNER_ADMIN=on that user is
        created when needed and holds the admin role on every visit.
        `app` (P4, none = main): the token is for that app. Only main creates
        users or makes the owner an administrator (the paired app does both on
        its own channel, link_account); another app needs the mapped user to be
        its member already. The identity's automatic account joins main once
        (`_auto_join`), also when the paired app created it. A paired app's
        token carries `vvs_user` when the user's own link names this very
        identity, or with AUTH_TUNNEL_PAIRED_BOX=on (the tunnel front checks the
        paired ViVeSecBox's certificate, so the identity is that box's user): its
        adapter then asks that box for the user's drives (Y2)."""
        app = self._app(app)
        identity = tunnel.normalize_vvs_user(vvs_user)
        if identity is None:
            raise AuthError("invalid_vvs_user", 400)
        if vvs_session is not None and (not isinstance(vvs_session, str)
                                        or len(vvs_session) > tunnel.MAX_SESSION_LENGTH):
            raise AuthError("invalid_vvs_session", 400)
        if not isinstance(owner, bool):
            raise AuthError("invalid_owner", 400)
        main = app == MAIN_APP
        user = self._tunnel_user(identity, client, create=main,
                                 owner=main and owner and self.settings.tunnel_owner_admin, app=app)
        user = self._tunnel_visit(user, app)
        claims = tunnel.token_claims(self.settings, user, tunnel.session_id(identity, vvs_session or ""),
                                     self.clock(), app)
        if app in self.settings.paired_apps and (
                self.settings.tunnel_paired_box or self._active_link(user["username"]) == identity):
            claims["vvs_user"] = identity
        return {"token": tunnel.sign(claims, self.jwt_secret), "expires_at": claims["exp"],
                "user": session_user(user), "app": app, "apps": self._member_apps(user)}

    def _tunnel_visit(self, user, app):
        """A tunnel user never signs in with a password, so the administrator's "last
        sign-in" stayed empty: the first token after a quiet spell (the idle time of a
        session) counts as the sign-in."""
        now = self.clock()
        last = user["last_login_at"]
        if last is not None and now - last < self.settings.session_idle_seconds:
            return user
        self.store.update_user(user["username"], now, last_login_at=now)
        return self.store.get_user(user["username"], app) or user

    def _tunnel_user(self, identity, client, create, owner=False, app=MAIN_APP):
        """The active local user a ViVeSecBox identity is mapped to, read now,
        as `app` sees it, or AuthError tunnel_user_unknown (403). A user an
        administrator deleted or suspended stays refused, the owner too."""
        name = self.tunnel_map.username_for(identity)
        if name is None and owner:
            name = self.tunnel_user_for(identity, ("analyst",), client=client, limit=tunnel.MAX_ENTRIES)
        elif name is None and create and self.settings.tunnel_autocreate_roles is not None:
            name = self.tunnel_user_for(identity, self.settings.tunnel_autocreate_roles, client=client)
        if name and (create or owner):
            self._auto_join(name, identity, app, client, owner)
        user = self.store.get_user(name, app) if name else None
        if user is None or user["status"] != "active" or not (user["member"] or owner):
            reason = "not mapped" if name is None else ("no such user" if user is None else
                                                        "suspended" if user["status"] != "active"
                                                        else "no access to app %s" % app)
            self._event("tunnel_refused", name or "", client=client,
                        detail="VVS-User %s: %s" % (identity, reason))
            raise AuthError("tunnel_user_unknown", 403)
        if user["source"] == DIRECTORY:
            try:
                user = self._directory_user(user, app)
            except AuthError as e:
                if e.code != "session_invalid":
                    raise
                raise AuthError("tunnel_user_unknown", 403)
            if not (user["member"] or owner):
                raise AuthError("tunnel_user_unknown", 403)
        elif owner and ADMIN_ROLE not in user["roles"]:
            # A directory user's roles belong to AD and the group map.
            user = self._owner_admin(user, identity, app, client)
        return user

    def _owner_admin(self, user, identity, app, client):
        """The ViVeSecBox owner holds the admin role in `app` (local users only)."""
        now = self.clock()
        self.store.update_user(user["username"], now, app=app,
                               roles=sorted(set(user["roles"]) | {ADMIN_ROLE}))
        self._event("tunnel_owner_admin", user["username"], actor="tunnel", client=client, app=app,
                    detail="VVS-User %s: ViVeSecBox owner" % identity)
        return self.store.get_user(user["username"], app)

    def _auto_join(self, name, identity, app, client, owner=False):
        """The automatic account of a ViVeSecBox identity (`vvs-<hash>`) joins
        every app it reaches once: with the AUTH_TUNNEL_AUTOCREATE roles (the
        owner: analyst), and in main the default rooms. An account an
        administrator took out of an app stays out; a mapped account of another
        name is the administrator's, never joined on its own."""
        if name != tunnel.auto_username(identity):
            return
        roles = self.settings.tunnel_autocreate_roles
        if roles is None and owner:
            roles = ("analyst",)
        if roles is None:
            return
        drives = list(self.settings.tunnel_default_drives) if app == MAIN_APP else []
        if self.store.auto_join(name, app, list(roles), drives, self.clock()):
            self._event("user_granted", name, actor="tunnel", client=client, app=app,
                        detail="VVS-User %s, roles=%s" % (identity, ",".join(roles)))

    def tunnel_user_for(self, identity, roles, actor="tunnel", client="", limit=None, app=MAIN_APP):
        """The local user of a ViVeSecBox identity, created and mapped when it has
        none: `vvs-<hash>`, member of `app` with the given roles, in main the
        default rooms (AUTH_TUNNEL_DEFAULT_DRIVES), no password (it signs in
        through the ViVeSecBox only). None when the limit of such users is
        reached."""
        limit = self.settings.tunnel_autocreate_max if limit is None else limit
        with self._tunnel_lock:
            mapping = self.tunnel_map.mapping()
            if self.tunnel_map.problem:
                return None  # a broken map is never overwritten
            if identity in mapping:
                return mapping[identity]
            if sum(1 for name in mapping.values() if name.startswith(tunnel.AUTO_PREFIX)) >= limit:
                self._event("tunnel_refused", "", actor=actor, client=client,
                            detail="VVS-User %s: the limit of %d automatic users is reached" % (identity, limit))
                return None
            name = tunnel.auto_username(identity)
            now = self.clock()
            if self.store.insert_user(name, now, app=app, source=LOCAL, password_hash=None,
                                      must_change_password=False, password_changed_at=now,
                                      display_name=normalize_display_name("ViVeSecBox " + identity),
                                      roles=_items(roles, ROLE_RE, "roles", True), groups=[],
                                      drives=list(self.settings.tunnel_default_drives) if app == MAIN_APP
                                      else []):
                self.store.auto_join(name, app, (), (), now)  # the marker: it joined `app` now
                self._event("tunnel_user_created", name, actor=actor, client=client, app=app,
                            detail="VVS-User %s, roles=%s" % (identity, ",".join(roles)))
            mapping[identity] = name
            tunnel.write_map(self.settings.tunnel_users_file, mapping)
            return name

    def change_password(self, session_secret, current, new, client=""):
        session, user = self._session(session_secret)
        if user["source"] != LOCAL:
            raise AuthError("managed_by_directory", 403)
        self._check_throttle(client)
        name = user["username"]
        if not passwords.verify_password(current, user["password_hash"] or ""):
            if self._user_failure(user, client, "bad_password_change"):
                # Someone is guessing from inside a session: end them all.
                self.store.delete_user_sessions(name)
            raise AuthError("wrong_password", 403)
        problem = passwords.policy_problem(new, name, self.settings.password_min_length)
        if problem:
            raise AuthError(problem, 400)
        if new == current:
            raise AuthError("password_unchanged", 400)
        now = self.clock()
        self.store.update_user(name, now, password_hash=passwords.hash_password(new),
                               must_change_password=False, password_changed_at=now, failed_count=0)
        ended = self.store.delete_user_sessions(name, keep=session["id"])
        self._end_viveflow(name)
        self._event("password_changed", name, actor=name, client=client,
                    detail="other sessions ended: %d" % ended)
        return {}

    def logout(self, session_secret, client=""):
        if isinstance(session_secret, str) and session_secret:
            session = self.store.get_session(session_secret)
            if session is not None:
                self.store.delete_session(session["id"])
                self._event("logout", session["username"], client=client,
                            detail="session " + session["id"])
                if not self.store.active_sessions(self.clock(), self.settings.session_idle_seconds) \
                        .get(session["username"]):
                    self._end_viveflow(session["username"])
        return {}

    # -- ViveFlow ----------------------------------------------------------------
    def viveflow_launch(self, session_secret, client=""):
        """What opens ViveFlow for the signed-in user (viveflow.py): a one-time path and the port."""
        session, user = self._session(session_secret)
        if user["must_change_password"]:
            raise AuthError("password_change_required", 403)
        self.store.touch_session(session["id"], self.clock())
        return self._viveflow_open(user, client)

    def viveflow_tunnel_launch(self, vvs_user, client=""):
        """The same for the account a ViVeSecBox identity is mapped to (the tunnel gateway's call)."""
        identity = tunnel.normalize_vvs_user(vvs_user)
        if identity is None:
            raise AuthError("invalid_vvs_user", 400)
        return self._viveflow_open(self._tunnel_user(identity, client, create=False), client)

    def _viveflow_open(self, user, client):
        if not self.viveflow:
            raise AuthError("not_found", 404)
        try:
            opened = self.viveflow.launch(user)
        except viveflow_module.Refused as e:
            self._event("viveflow_refused", user["username"], client=client, detail=e.code)
            raise AuthError(e.code, e.status)
        self._event("viveflow_opened", user["username"], client=client)
        return dict(opened, username=user["username"])

    # -- administration --------------------------------------------------------
    def admin_actor(self, session_secret, app=None):
        """The administrator of `app` behind a session, or AuthError."""
        app = self._app(app)
        session, user = self._session(session_secret, app)
        if user["must_change_password"]:
            raise AuthError("password_change_required", 403)
        if ADMIN_ROLE not in user["roles"]:
            raise AuthError("forbidden", 403)
        self.store.touch_session(session["id"], self.clock())
        return user["username"]

    def tunnel_admin_actor(self, vvs_user, client="", app=None):
        """The administrator of `app` (none = main) a ViVeSecBox identity is
        mapped to (the tunnel gateway's admin calls), or AuthError. The map and
        the user record are read on every call, so a removed mapping or role
        takes effect at once."""
        app = self._app(app)
        identity = tunnel.normalize_vvs_user(vvs_user)
        if identity is None:
            raise AuthError("invalid_vvs_user", 400)
        user = self._tunnel_user(identity, client, create=False, app=app)
        if ADMIN_ROLE not in user["roles"]:
            raise AuthError("forbidden", 403)
        return user["username"]

    def _mapped_identities(self):
        """{username: [VVS-User, ...]} of the tunnel map (who signs in as whom)."""
        mapped = {}
        for vvs_user, name in self.tunnel_map.mapping().items():
            mapped.setdefault(name, []).append(vvs_user)
        return mapped

    def _admin_view(self, user, now, mapped=None):
        if mapped is None:
            mapped = self._mapped_identities()
        return admin_user(user, now, self._active_link(user["username"]),
                          mapped.get(user["username"], ()))

    def list_users(self, app=None, actor=None):
        """The members of `app`, with their roles and rooms there.
        `account_admin_missing`: the apps of each account where `actor` is no
        administrator, so a change of the account itself (`_account_level`)
        would be refused; the page says so before it tries."""
        app = self._app(app)
        now = self.clock()
        sessions = self.store.active_sessions(now, self.settings.session_idle_seconds)
        mapped = self._mapped_identities()
        grants = self.store.user_grants(actor) if actor else None
        return [dict(self._admin_view(user, now, mapped), sessions=sessions.get(user["username"], 0),
                     account_admin_missing=[] if grants is None else sorted(
                         a for a in user["apps"] if ADMIN_ROLE not in grants.get(a, ())))
                for user in self.store.list_users(app)]

    def create_user(self, actor, username, password, display_name="", roles=(), groups=(),
                    drives=(), temporary=True, client="", app=None):
        app = self._app(app)
        name = normalize_username(username)
        if name is None:
            raise AuthError("invalid_username", 400)
        problem = passwords.policy_problem(password, name, self.settings.password_min_length)
        if problem:
            raise AuthError(problem, 400)
        fields = {"display_name": normalize_display_name(display_name),
                  "roles": _items(roles, ROLE_RE, "roles", True),
                  "groups": _items(groups, GROUP_RE, "groups", True),
                  "drives": normalize_drives(drives)}
        now = self.clock()
        if not self.store.insert_user(name, now, app=app, source="local",
                                      password_hash=passwords.hash_password(password),
                                      must_change_password=bool(temporary),
                                      password_changed_at=now, **fields):
            raise AuthError("user_exists", 409)
        self._event("user_created", name, actor=actor, client=client, app=app,
                    detail="roles=%s" % ",".join(fields["roles"]))
        return self._admin_view(self.store.get_user(name, app), now)

    def update_user(self, actor, username, display_name=None, roles=None, groups=None,
                    drives=None, status=None, client="", app=None, root=False):
        """Roles and rooms change in `app`; the name, the groups and the status
        belong to the account (`account_level`)."""
        app = self._app(app)
        user = self._require_member(username, app)
        # The edit form sends the name and the groups with every save: unchanged,
        # they are no change of the account, so a room or role edit in this app
        # does not need an administrator of the account's other apps.
        if display_name is not None and normalize_display_name(display_name) == user["display_name"]:
            display_name = None
        # Groups are stored in lower case; an account saved before that keeps its
        # upper-case groups until they really change (group: principals ignore case).
        if groups is not None and _items(groups, GROUP_RE, "groups", True) \
                == _items(user["groups"], GROUP_RE, "groups", True):
            groups = None
        if user["source"] != LOCAL and (display_name is not None or groups is not None or (
                app == MAIN_APP and (roles is not None or drives is not None))):
            # The directory and the group map own these (in the main app); a
            # local edit would be overwritten at the next refresh anyway.
            raise AuthError("managed_by_directory", 409)
        if display_name is not None or groups is not None or status is not None:
            self._account_level(actor, user, root)
        fields = {}
        if display_name is not None:
            fields["display_name"] = normalize_display_name(display_name)
        if roles is not None:
            fields["roles"] = _items(roles, ROLE_RE, "roles", True)
        if groups is not None:
            fields["groups"] = _items(groups, GROUP_RE, "groups", True)
        if drives is not None:
            fields["drives"] = normalize_drives(drives)
        if status is not None:
            if status not in STATUSES:
                raise AuthError("invalid_status", 400)
            fields["status"] = status
        now = self.clock()
        if self.store.update_user(user["username"], now, keep_admin=True, app=app, **fields) is None:
            raise AuthError("last_admin", 409)
        if fields.get("status") == "suspended":
            self.store.delete_user_sessions(user["username"])
        self._event("user_updated", user["username"], actor=actor, client=client,
                    app=app if ("roles" in fields or "drives" in fields) else "",
                    detail="fields=%s" % ",".join(sorted(fields)))
        return self._admin_view(self.store.get_user(user["username"], app), now)

    def grant_user(self, actor, username, roles=(), drives=(), client="", app=None):
        """Let an existing account into `app` (P3: a Matrix user into the
        Office AI). Its password, 2FA and other apps stay as they are."""
        app = self._app(app)
        user = self._require_user(username, app)
        if user["member"]:
            raise AuthError("already_member", 409)
        fields = {"roles": _items(roles, ROLE_RE, "roles", True), "drives": normalize_drives(drives)}
        now = self.clock()
        self.store.update_user(user["username"], now, app=app, **fields)
        self._event("user_granted", user["username"], actor=actor, client=client, app=app,
                    detail="roles=%s" % ",".join(fields["roles"]))
        return self._admin_view(self.store.get_user(user["username"], app), now)

    def revoke_user(self, actor, username, client="", app=None):
        """Take `app` away from an account; the account and its other apps stay."""
        app = self._app(app)
        user = self._require_member(username, app)
        if self.store.revoke_grant(user["username"], app, keep_admin=True, now=self.clock()) is None:
            raise AuthError("last_admin", 409)
        if not self.store.user_grants(user["username"]):
            self.store.delete_user_sessions(user["username"])
        if app in self.settings.paired_apps:
            self._drop_link(user["username"], actor, client, "access to %s revoked" % app)
        self._event("user_revoked", user["username"], actor=actor, client=client, app=app)
        return {}

    def delete_user(self, actor, username, client="", app=None, root=False):
        app = self._app(app)
        user = self._require_member(username, app)
        self._account_level(actor, user, root)
        link = self.store.link_of(username=user["username"])
        if self.store.delete_user(user["username"], keep_admin=True) is None:
            raise AuthError("last_admin", 409)
        if link is not None:
            self._drop_link(user["username"], actor, client, "user deleted", row=link)
        self._event("user_deleted", user["username"], actor=actor, client=client)
        return {}

    def reset_totp(self, actor, username, client="", app=None, root=False):
        """Drop the user's authenticator: the next login enrols a new one.
        Every session of the user ends, and so does the ViVeSecBox link: whoever
        holds the new authenticator has to be linked by the ViVeSecBox user again."""
        app = self._app(app)
        user = self._require_member(username, app)
        self._account_level(actor, user, root)
        now = self.clock()
        self.store.update_user(user["username"], now, totp_secret=None, totp_last_step=None)
        ended = self.store.delete_user_sessions(user["username"])
        self._end_viveflow(user["username"])
        self._drop_link(user["username"], actor, client, "2FA reset")
        self._event("totp_reset", user["username"], actor=actor, client=client,
                    detail="sessions ended: %d" % ended)
        return self._admin_view(self.store.get_user(user["username"], app), now)

    def unlock(self, actor, username, client="", app=None, root=False):
        app = self._app(app)
        user = self._require_member(username, app)
        self._account_level(actor, user, root)
        now = self.clock()
        self.store.update_user(user["username"], now, failed_count=0, locked_until=0)
        self._event("account_unlocked", user["username"], actor=actor, client=client)
        return self._admin_view(self.store.get_user(user["username"], app), now)

    def reset_password(self, actor, username, password, temporary=True, client="", app=None, root=False):
        """A new password set by an administrator; like the 2FA reset it ends
        the sessions and the ViVeSecBox link."""
        app = self._app(app)
        user = self._require_member(username, app)
        if user["source"] != LOCAL:
            raise AuthError("managed_by_directory", 409)
        self._account_level(actor, user, root)
        problem = passwords.policy_problem(password, user["username"], self.settings.password_min_length)
        if problem:
            raise AuthError(problem, 400)
        now = self.clock()
        self.store.update_user(user["username"], now, password_hash=passwords.hash_password(password),
                               must_change_password=bool(temporary), password_changed_at=now,
                               failed_count=0, locked_until=0)
        ended = self.store.delete_user_sessions(user["username"])
        self._end_viveflow(user["username"])
        self._drop_link(user["username"], actor, client, "password reset")
        self._event("password_reset", user["username"], actor=actor, client=client,
                    detail="sessions ended: %d" % ended)
        return self._admin_view(self.store.get_user(user["username"], app), now)

    def unlink_user(self, actor, username, client="", app=None):
        """An administrator removes a user's ViVeSecBox link (never makes one)."""
        app = self._paired_app(app)
        user = self._require_member(username, app)
        if self._drop_link(user["username"], actor, client, "removed by an administrator") is None:
            raise AuthError("not_linked", 404)
        return self._admin_view(self.store.get_user(user["username"], app), self.clock())

    def list_events(self, limit=200, username=None, before=None, app=None):
        return self.store.list_events(limit, normalize_username(username) if username else None,
                                      before, self._app(app))

    # -- ViVeSecBox link (paired apps) -------------------------------------------
    def _link_codes(self):
        if not self.settings.link_codes:
            # 403, not 404: the paired adapter reads a 404 as "no link service".
            raise AuthError("link_codes_off", 403)

    def link_start(self, session_secret, app, client=""):
        """A short code the signed-in user gives to their own ViVeSecBox user."""
        app = self._paired_app(app)
        self._link_codes()
        session, user = self._session(session_secret, app)
        if user["must_change_password"]:
            raise AuthError("password_change_required", 403)
        if not user["member"]:
            raise AuthError("app_forbidden", 403)
        if self._active_link(user["username"]):
            raise AuthError("already_linked", 409)
        now = self.clock()
        self.store.touch_session(session["id"], now)
        code = "".join(secrets.choice(LINK_ALPHABET) for _ in range(LINK_CODE_LENGTH))
        expires = now + self.settings.link_code_seconds
        self.store.create_link_code(user["username"], app, code, expires)
        self._event("link_code_created", user["username"], actor=user["username"], client=client, app=app)
        return {"code": code[:4] + "-" + code[4:], "expires_at": expires}

    def link_remove(self, session_secret, app, client=""):
        """The signed-in user removes their own link."""
        app = self._paired_app(app)
        _session, user = self._session(session_secret, app)
        self._drop_link(user["username"], user["username"], client, "removed by the user")
        return {}

    def _link_target(self, vvs_user, code, app, take=False):
        """(ViVeSecBox identity, local user) a code links, or AuthError."""
        identity = tunnel.normalize_vvs_user(vvs_user)
        if identity is None:
            raise AuthError("invalid_vvs_user", 400)
        if self.link_guesses.blocked(identity) or self.link_guesses_box.blocked("box"):
            self._event("link_throttled", app=app, detail="VVS-User %s" % identity)
            raise AuthError("too_many_attempts", 429)
        normalized = normalize_link_code(code)
        name = self.store.link_code_user(normalized, app, self.clock(), take) if normalized else None
        user = self.store.get_user(name, app) if name else None
        if user is None or not user["member"] or user["status"] != "active":
            self.link_guesses.failure(identity)
            self.link_guesses_box.failure("box")
            self._event("link_failed", app=app, detail="VVS-User %s: wrong or expired code" % identity)
            raise AuthError("invalid_code", 403)
        mapped = self.tunnel_map.username_for(identity)
        # The identity's own automatic account gives way to the account it links.
        if mapped not in (None, name, tunnel.auto_username(identity)) or self._active_link(name):
            raise AuthError("already_linked", 409)
        if self.tunnel_map.problem:
            raise AuthError("tunnel_map_unusable", 503)
        return identity, user

    def link_preview(self, vvs_user, code, app):
        """Whose account a code belongs to, for the ViVeSecBox user to check
        before approving. The code stays valid."""
        app = self._paired_app(app)
        self._link_codes()
        _identity, user = self._link_target(vvs_user, code, app)
        return {"username": user["username"], "display_name": user["display_name"]}

    def link_confirm(self, vvs_user, code, app, client=""):
        """The ViVeSecBox user approved: link it to the code's local user."""
        app = self._paired_app(app)
        self._link_codes()
        with self._tunnel_lock:
            identity, user = self._link_target(vvs_user, code, app)
            name = user["username"]
            if self.store.link_code_user(normalize_link_code(code), app, self.clock(), take=True) != name:
                raise AuthError("invalid_code", 403)
            # Links the map no longer agrees with are dead; they must not block.
            self.store.delete_link(username=name)
            self.store.delete_link(vvs_user=identity)
            mapping = self.tunnel_map.mapping()
            # The map entry of the identity's automatic account is replaced (and
            # removed with the link); the account itself stays.
            current = mapping.get(identity)
            own_map = current is None or (current == tunnel.auto_username(identity) and current != name)
            if not self.store.add_link(identity, name, app, self.clock(), own_map):
                raise AuthError("already_linked", 409)
            if own_map:
                mapping[identity] = name
                tunnel.write_map(self.settings.tunnel_users_file, mapping)
        self._event("vvs_linked", name, actor="vvs:" + identity, client=client, app=app,
                    detail="VVS-User %s" % identity)
        return {"username": name, "display_name": user["display_name"]}

    def link_rooms(self, vvs_user, app):
        """The local user a ViVeSecBox user is linked to in `app`, with its rooms
        there (the paired adapter adds them to that user's scope)."""
        app = self._paired_app(app)
        identity = tunnel.normalize_vvs_user(vvs_user)
        if identity is None:
            raise AuthError("invalid_vvs_user", 400)
        row = self.store.link_of(vvs_user=identity)
        name = row["username"] if row and self._active_link(row["username"]) == identity else None
        user = self.store.get_user(name, app) if name else None
        if user is None or not user["member"] or user["status"] != "active":
            return {"username": None, "drives": []}
        return {"username": name, "display_name": user["display_name"], "drives": list(user["drives"])}

    def link_account(self, vvs_user, app, owner=False, client=""):
        """The local account of the ViVeSecBox user the paired adapter's mTLS
        channel names, as `app` sees it -- the same account the tunnel signs it
        in as (the tunnel map): created when it has none, like the Matrix's
        tunnel sign-in does (AUTH_TUNNEL_AUTOCREATE, or the owner with
        AUTH_TUNNEL_OWNER_ADMIN, who then holds the admin role in `app`). The
        adapter adds the account's roles, groups and rooms to that caller.
        A suspended, deleted or non-member account answers `username: None`."""
        app = self._paired_app(app)
        identity = tunnel.normalize_vvs_user(vvs_user)
        if identity is None:
            raise AuthError("invalid_vvs_user", 400)
        if not isinstance(owner, bool):
            raise AuthError("invalid_owner", 400)
        owner = owner and self.settings.tunnel_owner_admin
        none = {"username": None, "roles": [], "groups": [], "drives": []}
        name = self.tunnel_map.username_for(identity)
        if name is None and owner:
            name = self.tunnel_user_for(identity, ("analyst",), client=client, limit=tunnel.MAX_ENTRIES,
                                        app=app)
        elif name is None and self.settings.tunnel_autocreate_roles is not None:
            name = self.tunnel_user_for(identity, self.settings.tunnel_autocreate_roles, client=client,
                                        app=app)
        if name is None:
            return none
        self._auto_join(name, identity, app, client, owner)
        user = self.store.get_user(name, app)
        if user is None or user["status"] != "active" or not (user["member"] or owner):
            return none
        if user["source"] == DIRECTORY:
            try:
                user = self._directory_user(user, app)
            except AuthError:
                return none
            if not user["member"]:
                return none
        elif owner and ADMIN_ROLE not in user["roles"]:
            user = self._owner_admin(user, identity, app, client)
        return {"username": user["username"], "display_name": user["display_name"],
                "roles": list(user["roles"]), "groups": list(user["groups"]),
                "drives": list(user["drives"])}

    def link_principal(self, username, app, principal_key=False):
        """A local account of `app` as a scheduled run needs it, without a session or
        a token: its state (`active`, `suspended`; `revoked` when it is no member of
        the app any more or the directory no longer lets it in), and while active its
        roles, groups, rooms and linked ViVeSecBox user -- what its next token would
        carry. The paired adapter asks (link key) for its paired app; with the
        principal key (`principal_key`) an adapter of AUTH_PRINCIPAL_APPS asks for its
        own app (the Matrix's schedules). An unknown name is 404
        `user_not_found` (deleted); the directory being unreachable past its grace
        is 503, never a grant."""
        if principal_key:
            app = self._app(app)
            if app not in self.settings.principal_apps:
                raise AuthError("not_principal_app", 404)
        else:
            app = self._paired_app(app)
        name = normalize_username(username)
        if not name:
            raise AuthError("invalid_username", 400)
        user = self.store.get_user(name, app)
        if user is None:
            raise AuthError("user_not_found", 404)
        state = "active"
        if user["status"] != "active":
            state = "suspended"
        elif not user["member"]:
            state = "revoked"
        elif user["source"] == DIRECTORY:
            try:
                user = self._directory_user(user, app)
            except AuthError as e:
                if e.status == 503:
                    raise
                state = "revoked"
            else:
                if user is None:
                    raise AuthError("user_not_found", 404)
                if user["status"] != "active" or not user["member"]:
                    state = "revoked"
        if state != "active":
            return {"username": name, "state": state, "roles": [], "groups": [], "drives": [],
                    "vvs_user": None}
        return {"username": user["username"], "state": state,
                "display_name": user["display_name"], "roles": list(user["roles"]),
                "groups": list(user["groups"]), "drives": list(user["drives"]),
                "vvs_user": self._active_link(user["username"])}

    # -- administration: the box and the directory (S7) -------------------------
    def system(self):
        """What the administration page shows about this service: the box's
        time (the browser compares it with its own clock), whether the kernel
        clock is synchronised, and the directory state."""
        return {"now": self.clock(), "clock": self.kernel_clock(),
                "totp_step_seconds": totp.PERIOD, "totp_tolerance_steps": totp.WINDOW,
                "directory": {"state": self.directory.state,
                              "problem": self.directory.problem or None}}

    def directory_info(self):
        """The directory settings without secrets, and the group map."""
        settings = self.settings
        group_map, error, version = directory_module.group_map_snapshot(settings.ldap_map_file)
        users = [user for user in self.store.list_users() if user["source"] == DIRECTORY]
        return {"state": self.directory.state, "problem": self.directory.problem or None,
                "urls": list(settings.ldap_urls), "base_dn": settings.ldap_base_dn,
                "bind_dn": settings.ldap_bind_dn, "user_attribute": settings.ldap_user_attribute,
                "pins": len(settings.ldap_tls_pins), "ca_file": bool(settings.ldap_ca_file),
                "refresh_seconds": settings.ldap_refresh_seconds,
                "max_stale_seconds": settings.ldap_max_stale_seconds,
                "users": len(users),
                "map": group_map.as_dict() if group_map is not None else None,
                "map_error": error, "map_version": version}

    def set_group_map(self, actor, data, base, client=""):
        """Validate and write the group map. `base` is the `map_version` the
        page read; a map changed meanwhile is not overwritten (409). Directory
        users get the new roles and rooms at their next request."""
        try:
            group_map = directory_module.parse_group_map(data)
        except ValueError as e:
            raise AuthError("invalid_group_map", 400, str(e))
        path = self.settings.ldap_map_file
        with self._map_lock:
            _current, _error, version = directory_module.group_map_snapshot(path)
            if not isinstance(base, str) or base != version:
                raise AuthError("map_changed", 409)
            text = json.dumps(group_map.as_dict(), indent=2, ensure_ascii=False) + "\n"
            directory_module.write_private(path, text.encode("utf-8"))
        now = self.clock()
        self.store.expire_directory_sync(now - self.settings.ldap_refresh_seconds)
        self._event("group_map_updated", actor=actor, client=client,
                    detail="groups=%d roles=%d" % (len(group_map.groups), len(group_map.roles)))
        return self.directory_info()

    def directory_check(self, actor, username=None, client=""):
        """The service account bind, whether each mapped group exists, and what
        `username` would get -- without any user password."""
        if self.directory.state != "ready":
            raise AuthError("directory_" + self.directory.state, 409)
        name = None
        if username:
            name = normalize_username(username)
            if name is None:
                raise AuthError("invalid_username", 400)
        self._event("directory_checked", name or "", actor=actor, client=client)
        try:
            return self.directory.check(name)
        except directory_module.Unavailable as e:
            return {"error": e.reason}
