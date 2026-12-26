"""SQLite store of the authentication service: users, their grants per app,
sessions, login challenges, ViVeSecBox links and the event log.

One account (password, TOTP, status, groups) can belong to several apps of the
box -- the Matrix AI (`main`) and the Office AI (P3). What it may do in an app
lives in that app's grant (`app_grants`: roles and rooms); an account without a
grant is not a member of the app. Schema 3 moved the roles and rooms of every
existing user into the `main` grant once; `users.roles`/`users.drives` keep a
copy of the `main` grant so an older service build still reads the same rights.
`auto_grants` records each app an automatic ViVeSecBox account (`vvs-...`)
joined on its own once, or an administrator granted or revoked, so an
administrator's later revoke stays.

Secrets that grant access (session and challenge tokens) are stored as SHA-256
hashes only, so a copy of the database does not let anyone in. The TOTP
secrets have to be stored as they are; the database is created 0600 and, on a
production box, lives on the encrypted volume (E05).

One connection serialised by a lock: the service is small and the writes are
short. The steps that must not race -- consuming a challenge, accepting a TOTP
time step -- are single conditional statements that report whether they won.
"""
import hashlib
import json
import os
import sqlite3
import threading

SCHEMA_VERSION = 3
ADMIN_ROLE = "admin"
MAIN_APP = "main"
# The accounts the ViVeSecBox tunnel creates (tunnel.AUTO_PREFIX).
AUTO_PREFIX = "vvs-"
# Columns added after version 1; an older database gets them on open.
_ADDED_COLUMNS = (("users", "directory_dn", "TEXT"), ("users", "directory_synced_at", "REAL"),
                  ("events", "app", "TEXT NOT NULL DEFAULT ''"))

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users (
    username TEXT PRIMARY KEY,
    display_name TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'local',
    password_hash TEXT,
    roles TEXT NOT NULL DEFAULT '[]',
    user_groups TEXT NOT NULL DEFAULT '[]',
    drives TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'active',
    must_change_password INTEGER NOT NULL DEFAULT 0,
    totp_secret TEXT,
    totp_last_step INTEGER,
    failed_count INTEGER NOT NULL DEFAULT 0,
    locked_until REAL NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    password_changed_at REAL,
    last_login_at REAL,
    directory_dn TEXT,
    directory_synced_at REAL
);
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    secret_hash TEXT NOT NULL UNIQUE,
    username TEXT NOT NULL,
    created_at REAL NOT NULL,
    last_seen REAL NOT NULL,
    expires_at REAL NOT NULL,
    client TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS sessions_user ON sessions (username);
CREATE TABLE IF NOT EXISTS challenges (
    secret_hash TEXT PRIMARY KEY,
    username TEXT NOT NULL,
    stage TEXT NOT NULL,
    pending_secret TEXT,
    expires_at REAL NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    client TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at REAL NOT NULL,
    event TEXT NOT NULL,
    username TEXT NOT NULL DEFAULT '',
    actor TEXT NOT NULL DEFAULT '',
    client TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS app_grants (
    username TEXT NOT NULL,
    app TEXT NOT NULL,
    roles TEXT NOT NULL DEFAULT '[]',
    drives TEXT NOT NULL DEFAULT '[]',
    created_at REAL NOT NULL,
    PRIMARY KEY (username, app)
);
CREATE TABLE IF NOT EXISTS vvs_links (
    vvs_user TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    app TEXT NOT NULL,
    created_at REAL NOT NULL,
    own_map INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS link_codes (
    code_hash TEXT PRIMARY KEY,
    username TEXT NOT NULL,
    app TEXT NOT NULL,
    expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS viveflow_names (
    name TEXT PRIMARY KEY,
    username TEXT NOT NULL,
    account_created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS viveflow_ending (name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS auto_grants (
    username TEXT NOT NULL,
    app TEXT NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (username, app)
);
"""

_LIST_FIELDS = {"groups": "user_groups"}
# Per app: in `app_grants`, mirrored into `users` for the main app.
_GRANT_FIELDS = ("roles", "drives")
_PLAIN_FIELDS = ("display_name", "source", "password_hash", "status", "must_change_password",
                 "totp_secret", "totp_last_step", "failed_count", "locked_until",
                 "password_changed_at", "last_login_at", "directory_dn", "directory_synced_at")


def secret_hash(secret):
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def _user(row, grant, apps):
    """A user record as seen from one app: `roles` and `drives` are that app's
    grant (empty without one), `member` whether there is one, `apps` every app
    the account belongs to."""
    if row is None:
        return None
    user = dict(row)
    for field, column in _LIST_FIELDS.items():
        user[field] = json.loads(user.pop(column) or "[]")
    for field in _GRANT_FIELDS:
        user.pop(field, None)
        user[field] = json.loads(grant[field] or "[]") if grant is not None else []
    user["member"] = grant is not None
    user["apps"] = sorted(apps)
    user["must_change_password"] = bool(user["must_change_password"])
    return user


class Store:
    def __init__(self, path):
        self.path = path
        directory = os.path.dirname(os.path.abspath(path))
        os.makedirs(directory, mode=0o700, exist_ok=True)
        if not os.path.exists(path):
            os.close(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600))
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock, self._conn:
            self._conn.executescript(_SCHEMA)
            for table, column, kind in _ADDED_COLUMNS:
                present = {row["name"] for row in self._conn.execute("PRAGMA table_info(%s)" % table)}
                if column not in present:
                    self._conn.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, column, kind))
            # Once: the rights of a schema 1-2 database belong to the main app.
            # The marker keeps a later revoke from being undone at the next start.
            if self._conn.execute("SELECT 1 FROM meta WHERE key = 'app_grants'").fetchone() is None:
                self._conn.execute("INSERT OR IGNORE INTO app_grants (username, app, roles, drives, "
                                   "created_at) SELECT username, ?, roles, drives, created_at FROM users",
                                   (MAIN_APP,))
                self._conn.execute("INSERT INTO meta (key, value) VALUES ('app_grants', ?)", (MAIN_APP,))
            # Once: the automatic ViVeSecBox users made before `auto_grants`
            # joined main when created, and an app an administrator took from
            # one stays taken (auto_join never undoes either).
            if self._conn.execute("SELECT 1 FROM meta WHERE key = 'auto_grants'").fetchone() is None:
                self._conn.execute("INSERT OR IGNORE INTO auto_grants (username, app, created_at) "
                                   "SELECT username, ?, created_at FROM users WHERE username LIKE ?",
                                   (MAIN_APP, AUTO_PREFIX + "%"))
                self._conn.execute("INSERT OR IGNORE INTO auto_grants (username, app, created_at) "
                                   "SELECT username, app, MIN(at) FROM events WHERE event = 'user_revoked' "
                                   "AND app != '' AND username LIKE ? GROUP BY username, app",
                                   (AUTO_PREFIX + "%",))
                self._conn.execute("INSERT INTO meta (key, value) VALUES ('auto_grants', '1')")
            self._conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('schema', ?)",
                               (str(SCHEMA_VERSION),))

    def close(self):
        with self._lock:
            self._conn.close()

    def _one(self, sql, args=()):
        with self._lock:
            return self._conn.execute(sql, args).fetchone()

    def _all(self, sql, args=()):
        with self._lock:
            return self._conn.execute(sql, args).fetchall()

    def _write(self, sql, args=()):
        with self._lock, self._conn:
            return self._conn.execute(sql, args).rowcount

    # -- users -----------------------------------------------------------------
    def _grant_rows(self, username):
        return {row["app"]: row for row in self._conn.execute(
            "SELECT * FROM app_grants WHERE username = ?", (username,))}

    def get_user(self, username, app=MAIN_APP):
        with self._lock:
            row = self._conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
            if row is None:
                return None
            grants = self._grant_rows(username)
        return _user(row, grants.get(app), grants)

    def user_grants(self, username):
        """{app: roles} of every app the account belongs to."""
        return {app: json.loads(row["roles"] or "[]")
                for app, row in self._all_grants(username).items()}

    def _all_grants(self, username):
        with self._lock:
            return self._grant_rows(username)

    def usernames(self):
        """Every account of the box."""
        return [row["username"] for row in self._all("SELECT username FROM users ORDER BY username")]

    def viveflow_name(self, username, account_created, reserved=()):
        """The account's name in ViveFlow, given out at the first call and never again to
        another account, not even to a later one of the same user name (viveflow.py)."""
        with self._lock, self._conn:
            row = self._conn.execute("SELECT name FROM viveflow_names WHERE username = ? AND account_created = ?",
                                     (username, account_created)).fetchone()
            if row is not None:
                return row["name"]
            # ViveFlow takes names of 3 characters or more.
            number = 1
            name = username if len(username) >= 3 else "%s-%d" % (username, number)
            while name in reserved or self._conn.execute("SELECT 1 FROM viveflow_names WHERE name = ?",
                                                         (name,)).fetchone():
                number += 1
                name = "%s-%d" % (username, number)
            self._conn.execute("INSERT INTO viveflow_names (name, username, account_created) VALUES (?, ?, ?)",
                               (name, username, account_created))
            return name

    def viveflow_end(self, name):
        """Note that the ViveFlow sessions of `name` have to end; kept until ViveFlow was told."""
        self._write("INSERT OR IGNORE INTO viveflow_ending (name) VALUES (?)", (name,))

    def viveflow_ending(self):
        return [row["name"] for row in self._all("SELECT name FROM viveflow_ending ORDER BY name")]

    def viveflow_ended(self, name):
        self._write("DELETE FROM viveflow_ending WHERE name = ?", (name,))

    def list_users(self, app=MAIN_APP):
        """The members of `app`."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT u.* FROM users u JOIN app_grants g ON g.username = u.username "
                "WHERE g.app = ? ORDER BY u.username", (app,)).fetchall()
            result = []
            for row in rows:
                grants = self._grant_rows(row["username"])
                result.append(_user(row, grants.get(app), grants))
        return result

    def insert_user(self, username, now, app=MAIN_APP, **fields):
        """A new account, member of `app` with the given roles and drives."""
        grant = {field: list(fields.pop(field, ()) or ()) for field in _GRANT_FIELDS}
        columns, values = ["username", "created_at", "updated_at"], [username, now, now]
        if app == MAIN_APP:
            columns += ["roles", "drives"]
            values += [json.dumps(grant["roles"]), json.dumps(grant["drives"])]
        for field, value in fields.items():
            column, value = self._column(field, value)
            columns.append(column)
            values.append(value)
        try:
            with self._lock, self._conn:
                self._conn.execute("INSERT INTO users (%s) VALUES (%s)"
                                   % (", ".join(columns), ", ".join("?" * len(values))), values)
                self._put_grant(username, app, grant["roles"], grant["drives"], now)
        except sqlite3.IntegrityError:
            return False
        return True

    def _put_grant(self, username, app, roles, drives, now):
        """Create or change a grant (lock held). None keeps a list as it is.
        Marks the app as decided for `auto_join`."""
        current = self._conn.execute("SELECT roles, drives FROM app_grants WHERE username = ? AND app = ?",
                                     (username, app)).fetchone()
        roles = json.dumps(list(roles)) if roles is not None else (current["roles"] if current else "[]")
        drives = json.dumps(list(drives)) if drives is not None else (current["drives"] if current else "[]")
        self._conn.execute("INSERT INTO app_grants (username, app, roles, drives, created_at) "
                           "VALUES (?, ?, ?, ?, ?) ON CONFLICT (username, app) DO UPDATE SET "
                           "roles = excluded.roles, drives = excluded.drives",
                           (username, app, roles, drives, now))
        self._conn.execute("INSERT OR IGNORE INTO auto_grants (username, app, created_at) VALUES (?, ?, ?)",
                           (username, app, now))
        if app == MAIN_APP:
            self._conn.execute("UPDATE users SET roles = ?, drives = ? WHERE username = ?",
                               (roles, drives, username))

    def update_user(self, username, now, keep_admin=False, app=MAIN_APP, **fields):
        """Update a user. `roles`/`drives` change the grant of `app` (created
        when missing), the other fields the account. With `keep_admin` the
        change is refused (None) when it would leave an app without an active
        administrator; the count and the change share one transaction, so
        parallel requests cannot both pass the check."""
        grant = {field: fields.pop(field) for field in _GRANT_FIELDS if field in fields}
        sets, values = ["updated_at = ?"], [now]
        for field, value in fields.items():
            column, value = self._column(field, value)
            sets.append("%s = ?" % column)
            values.append(value)
        values.append(username)
        with self._lock, self._conn:
            if keep_admin:
                apps = list(self._grant_rows(username)) if "status" in fields else []
                if "roles" in grant and app not in apps:
                    apps.append(app)
                for each in apps:
                    roles = grant["roles"] if each == app and "roles" in grant else None
                    if not self._keeps_an_admin(username, each, roles, fields.get("status")):
                        return None
            if self._conn.execute("UPDATE users SET %s WHERE username = ?" % ", ".join(sets),
                                  values).rowcount != 1:
                return False
            if grant:
                self._put_grant(username, app, grant.get("roles"), grant.get("drives"), now)
            return True

    def revoke_grant(self, username, app, keep_admin=False, now=0.0):
        """Drop the account's grant of `app`: True, False (none), None (refused
        by `keep_admin`). The app stays marked as decided for `auto_join`."""
        with self._lock, self._conn:
            if keep_admin and not self._keeps_an_admin(username, app, deleted=True):
                return None
            if app == MAIN_APP:
                self._conn.execute("UPDATE users SET roles = '[]', drives = '[]' WHERE username = ?",
                                   (username,))
            self._conn.execute("INSERT OR IGNORE INTO auto_grants (username, app, created_at) VALUES (?, ?, ?)",
                               (username, app, now))
            return self._conn.execute("DELETE FROM app_grants WHERE username = ? AND app = ?",
                                      (username, app)).rowcount == 1

    @staticmethod
    def _column(field, value):
        if field in _LIST_FIELDS:
            return _LIST_FIELDS[field], json.dumps(list(value))
        if field in _PLAIN_FIELDS:
            return field, int(value) if field == "must_change_password" else value
        raise ValueError("unknown user field %r" % field)

    def _keeps_an_admin(self, username, app, roles=None, status=None, deleted=False):
        """Whether `app` keeps an active administrator after changing
        `username` (its roles there, its status, or its removal from the app).
        Call with the lock held. An app without any administrator stays allowed
        to change (the first one is created from the shell)."""
        before = after = 0
        for row in self._conn.execute("SELECT g.username, g.roles, u.status FROM app_grants g "
                                      "JOIN users u ON u.username = g.username WHERE g.app = ?", (app,)):
            current_roles, current_status = json.loads(row["roles"] or "[]"), row["status"]
            before += ADMIN_ROLE in current_roles and current_status == "active"
            if row["username"] == username:
                if deleted:
                    continue
                current_roles = current_roles if roles is None else list(roles)
                current_status = current_status if status is None else status
            after += ADMIN_ROLE in current_roles and current_status == "active"
        return after > 0 or before == 0

    def delete_user(self, username, keep_admin=False):
        """Delete a user with their sessions, grants and link; None when
        `keep_admin` refuses."""
        with self._lock, self._conn:
            if keep_admin and not all(self._keeps_an_admin(username, app, deleted=True)
                                      for app in self._grant_rows(username)):
                return None
            for table in ("sessions", "challenges", "app_grants", "link_codes", "vvs_links", "auto_grants"):
                self._conn.execute("DELETE FROM %s WHERE username = ?" % table, (username,))
            return self._conn.execute("DELETE FROM users WHERE username = ?", (username,)).rowcount == 1

    def auto_join(self, username, app, roles, drives, now):
        """Once per account and app: an account not yet a member of `app` joins
        it with `roles` and `drives`. The marker is written either way, so a
        grant an administrator revokes later is never given back. True when
        the account joined now."""
        with self._lock, self._conn:
            if self._conn.execute("SELECT 1 FROM auto_grants WHERE username = ? AND app = ?",
                                  (username, app)).fetchone() is not None:
                return False
            if self._conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone() is None:
                return False
            self._conn.execute("INSERT INTO auto_grants (username, app, created_at) VALUES (?, ?, ?)",
                               (username, app, now))
            if self._conn.execute("SELECT 1 FROM app_grants WHERE username = ? AND app = ?",
                                  (username, app)).fetchone() is not None:
                return False
            self._put_grant(username, app, roles, drives, now)
            return True

    def add_failure(self, username, threshold, lock_until):
        """Count one failed attempt; at `threshold` lock the account until
        `lock_until` and restart the count. True when this locked it."""
        with self._lock, self._conn:
            row = self._conn.execute("SELECT failed_count FROM users WHERE username = ?",
                                     (username,)).fetchone()
            if row is None:
                return False
            count = row["failed_count"] + 1
            if count >= threshold:
                self._conn.execute("UPDATE users SET failed_count = 0, locked_until = ? "
                                   "WHERE username = ?", (lock_until, username))
                self._conn.execute("DELETE FROM challenges WHERE username = ?", (username,))
                return True
            self._conn.execute("UPDATE users SET failed_count = ? WHERE username = ?",
                               (count, username))
            return False

    def accept_totp_step(self, username, step):
        """Record `step` as used; False when it (or a later one) already was."""
        return self._write("UPDATE users SET totp_last_step = ? WHERE username = ? AND "
                           "totp_secret IS NOT NULL AND (totp_last_step IS NULL OR totp_last_step < ?)",
                           (step, username, step)) == 1

    def enroll_totp(self, username, secret, step, now):
        """Store the confirmed TOTP secret; False when one is already set."""
        return self._write("UPDATE users SET totp_secret = ?, totp_last_step = ?, updated_at = ? "
                           "WHERE username = ? AND totp_secret IS NULL",
                           (secret, step, now, username)) == 1

    # -- sessions --------------------------------------------------------------
    def create_session(self, session_id, secret, username, now, expires_at, client):
        self._write("INSERT INTO sessions (id, secret_hash, username, created_at, last_seen, "
                    "expires_at, client) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (session_id, secret_hash(secret), username, now, now, expires_at, client))

    def get_session(self, secret):
        row = self._one("SELECT * FROM sessions WHERE secret_hash = ?", (secret_hash(secret),))
        return dict(row) if row else None

    def touch_session(self, session_id, now):
        self._write("UPDATE sessions SET last_seen = ? WHERE id = ?", (now, session_id))

    def delete_session(self, session_id):
        return self._write("DELETE FROM sessions WHERE id = ?", (session_id,)) == 1

    def delete_user_sessions(self, username, keep=None):
        return self._write("DELETE FROM sessions WHERE username = ? AND id != ?",
                           (username, keep or ""))

    def count_sessions(self, username):
        return self._one("SELECT COUNT(*) AS n FROM sessions WHERE username = ?", (username,))["n"]

    def active_sessions(self, now, idle_seconds):
        """{username: number of sessions that are still valid}."""
        rows = self._all("SELECT username, COUNT(*) AS n FROM sessions WHERE expires_at > ? "
                         "AND last_seen > ? GROUP BY username", (now, now - idle_seconds))
        return {row["username"]: row["n"] for row in rows}

    def expire_directory_sync(self, synced_before):
        """Make every directory user's next request ask the directory again: a
        newer sync time is moved back to `synced_before`, an older one stays
        (so the outage grace period never grows)."""
        return self._write("UPDATE users SET directory_synced_at = ? WHERE source = 'ldap' AND "
                           "(directory_synced_at IS NULL OR directory_synced_at > ?)",
                           (synced_before, synced_before))

    # -- login challenges ------------------------------------------------------
    def create_challenge(self, secret, username, stage, pending_secret, expires_at, client):
        with self._lock, self._conn:
            # One open login per user: a new password step replaces the old one.
            self._conn.execute("DELETE FROM challenges WHERE username = ?", (username,))
            self._conn.execute("INSERT INTO challenges (secret_hash, username, stage, pending_secret, "
                               "expires_at, client) VALUES (?, ?, ?, ?, ?, ?)",
                               (secret_hash(secret), username, stage, pending_secret, expires_at, client))

    def get_challenge(self, secret):
        row = self._one("SELECT * FROM challenges WHERE secret_hash = ?", (secret_hash(secret),))
        return dict(row) if row else None

    def count_challenge_attempt(self, secret, limit):
        """One more wrong code; the challenge is dropped at `limit`."""
        with self._lock, self._conn:
            key = secret_hash(secret)
            self._conn.execute("UPDATE challenges SET attempts = attempts + 1 WHERE secret_hash = ?", (key,))
            self._conn.execute("DELETE FROM challenges WHERE secret_hash = ? AND attempts >= ?", (key, limit))

    def take_challenge(self, secret):
        """Consume a challenge; False when it was already used or dropped."""
        return self._write("DELETE FROM challenges WHERE secret_hash = ?", (secret_hash(secret),)) == 1

    def purge_expired(self, now, idle_seconds):
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM challenges WHERE expires_at <= ?", (now,))
            self._conn.execute("DELETE FROM sessions WHERE expires_at <= ? OR last_seen <= ?",
                               (now, now - idle_seconds))

    # -- events ----------------------------------------------------------------
    def add_event(self, now, event, username="", actor="", client="", detail="", app=""):
        self._write("INSERT INTO events (at, event, username, actor, client, detail, app) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)", (now, event, username or "", actor or "",
                                                     client or "", detail or "", app or ""))

    def list_events(self, limit=200, username=None, before=None, app=None):
        """The newest events first; `before` (an event id) pages further back.
        With `app`: the events of that app, and the account-level ones (no
        app) that name no user or a member of the app. The main app (the box)
        also sees those of names without an account: unknown or deleted users."""
        limit = max(1, min(int(limit), 1000))
        where, args = [], []
        if app:
            unknown = " OR username NOT IN (SELECT username FROM users)" if app == MAIN_APP else ""
            where.append("(app = ? OR (app = '' AND (username = '' OR username IN "
                         "(SELECT username FROM app_grants WHERE app = ?)%s)))" % unknown)
            args += [app, app]
        if username:
            where.append("username = ?")
            args.append(username)
        if before is not None:
            where.append("id < ?")
            args.append(int(before))
        sql = "SELECT * FROM events%s ORDER BY id DESC LIMIT ?" % (
            " WHERE " + " AND ".join(where) if where else "")
        return [dict(row) for row in self._all(sql, args + [limit])]

    # -- ViVeSecBox links (P3) -------------------------------------------------
    def create_link_code(self, username, app, code, expires_at):
        """The user's one open link code for `app` (a new one replaces it)."""
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM link_codes WHERE username = ? AND app = ?", (username, app))
            self._conn.execute("INSERT INTO link_codes (code_hash, username, app, expires_at) "
                               "VALUES (?, ?, ?, ?)", (secret_hash(code), username, app, expires_at))

    def link_code_user(self, code, app, now, take=False):
        """The user who asked for `code` in `app`, or None. `take` consumes it."""
        key = secret_hash(code)
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM link_codes WHERE expires_at <= ?", (now,))
            row = self._conn.execute("SELECT username FROM link_codes WHERE code_hash = ? AND app = ?",
                                     (key, app)).fetchone()
            if row is None:
                return None
            if take and self._conn.execute("DELETE FROM link_codes WHERE code_hash = ?",
                                           (key,)).rowcount != 1:
                return None
            return row["username"]

    def add_link(self, vvs_user, username, app, now, own_map):
        """False when either side is linked already. `own_map`: the link wrote
        the tunnel map entry (removed with the link)."""
        try:
            self._write("INSERT INTO vvs_links (vvs_user, username, app, created_at, own_map) "
                        "VALUES (?, ?, ?, ?, ?)", (vvs_user, username, app, now, int(bool(own_map))))
        except sqlite3.IntegrityError:
            return False
        return True

    def link_of(self, username=None, vvs_user=None):
        if username is not None:
            row = self._one("SELECT * FROM vvs_links WHERE username = ?", (username,))
        else:
            row = self._one("SELECT * FROM vvs_links WHERE vvs_user = ?", (vvs_user,))
        return dict(row) if row else None

    def delete_link(self, username=None, vvs_user=None):
        """The removed link of `username` (or of `vvs_user`), or None."""
        with self._lock, self._conn:
            if username is not None:
                row = self._conn.execute("SELECT * FROM vvs_links WHERE username = ?", (username,)).fetchone()
            else:
                row = self._conn.execute("SELECT * FROM vvs_links WHERE vvs_user = ?", (vvs_user,)).fetchone()
            if row is None:
                return None
            username = row["username"]
            self._conn.execute("DELETE FROM vvs_links WHERE username = ?", (username,))
            self._conn.execute("DELETE FROM link_codes WHERE username = ?", (username,))
            return dict(row)
