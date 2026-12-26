"""ViveFlow (AI1Q's SuperAgent) sign-in: the box's accounts open it without a password of its own.

Who may use it is a role an administrator gives in any app of the account (or a
directory group map gives): `viveflow`, or `viveflow-admin` for its administrator.
Nobody has either by default.

ViveFlow keeps its own accounts. This service writes them over ViveFlow's
integration API (loopback, AUTH_VIVEFLOW_KEY_FILE) and asks for the one-time
code that opens a session (`launch`). A worker keeps them in step: at every change
of an account, and every INTERVAL_SECONDS for what it missed (manage.py, ViveFlow
not running). An account without the role, suspended or deleted here is disabled
there, which ends its sessions. Signing out here ends them too, once the account has
no other session on the box; so does a password or 2FA reset.

ViveFlow keeps the files of a deleted account and shows them to the next account of
the same name. So each account gets a ViveFlow name of its own (store.viveflow_name)
and a name is never given out twice.

A directory (AD) account is enabled there only while a session it opened may run, and
only as long as the directory still lets it in.
"""
import http.client
import json
import re
import sys
import threading
import time
import urllib.parse

APP = "viveflow"
USER_ROLE, ADMIN_ROLE = "viveflow", "viveflow-admin"
ROLES = (USER_ROLE, ADMIN_ROLE)
# ViveFlow's emergency administrator (scripts/spark/spark_install.py SUPERAGENT_ADMIN).
RESERVED_NAMES = ("viveflow-breakglass",)
INTERVAL_SECONDS = 30
# SUPERAGENT_INTEGRATION_SESSION_HOURS as the installer sets it.
SESSION_SECONDS = 12 * 3600
LAUNCH_PATH = re.compile(r"^/integration/launch\?code=[A-Za-z0-9_-]{16,256}$")
USERS = "/api/integration/users"


class Refused(Exception):
    def __init__(self, code, status):
        super().__init__(code)
        self.code = code
        self.status = status


class Unavailable(Exception):
    """ViveFlow did not answer, or not as its integration API should."""


class Client:
    def __init__(self, url, key, timeout=10):
        self.url = urllib.parse.urlsplit(url)
        self.key = key
        self.timeout = timeout

    def call(self, method, path, body=None):
        connection = http.client.HTTPConnection(self.url.hostname, self.url.port, timeout=self.timeout)
        try:
            connection.request(method, path, None if body is None else json.dumps(body).encode("utf-8"),
                               {"Content-Type": "application/json", "Authorization": "Bearer " + self.key})
            response = connection.getresponse()
            data = response.read()
            answer = json.loads(data or b"{}")
        except (OSError, http.client.HTTPException, ValueError) as e:
            raise Unavailable(type(e).__name__)
        finally:
            connection.close()
        if response.status in (401, 404) and path == USERS or response.status >= 500 or not isinstance(answer, dict):
            raise Unavailable("HTTP %d" % response.status)
        return response.status, answer


def user_path(name):
    return "%s/%s" % (USERS, urllib.parse.quote(name, safe=""))


class Viveflow:
    """`directory_user(user)`: the refreshed record of a directory user, or an exception."""

    def __init__(self, store, client, port, clock=time.time, directory_user=None):
        self.store = store
        self.client = client
        self.port = port
        self.clock = clock
        self.directory_user = directory_user
        self._lock = threading.Lock()  # one conversation with ViveFlow at a time
        self._opened = {}  # directory accounts: username -> last launch
        self._wake = threading.Event()
        self._problem = None

    def role_of(self, username):
        """"admin", "user" or None: the ViveFlow role of an account."""
        roles = {role for granted in self.store.user_grants(username).values() for role in granted}
        return "admin" if ADMIN_ROLE in roles else "user" if USER_ROLE in roles else None

    def _name(self, user):
        return self.store.viveflow_name(user["username"], user["created_at"], RESERVED_NAMES)

    def _put(self, name, role, display_name):
        # Every field, every time: ViveFlow clears the ones left out.
        status, _ = self.client.call("PUT", user_path(name), {
            "role": role, "email": "", "display_name": display_name, "disabled": False})
        return status

    def _end(self, name):
        self.client.call("POST", "/api/integration/logout", {"username": name})

    # -- requests ----------------------------------------------------------------
    def launch(self, user):
        """{path, expires_in, port}: what opens a ViveFlow session of `user` (checked and
        refreshed by the caller)."""
        role = self.role_of(user["username"])
        if role is None or user["status"] != "active":
            raise Refused("viveflow_forbidden", 403)
        try:
            with self._lock:
                self._end_queued()
                name = self._name(user)
                status = self._put(name, role, user["display_name"])
                if status == 403:
                    raise Refused("viveflow_license", 403)
                if status != 200:
                    raise Unavailable("user: HTTP %d" % status)
                status, answer = self.client.call("POST", "/api/integration/launch", {"username": name, "next": "/"})
        except Unavailable as e:
            sys.stderr.write("[auth] ViveFlow: %s\n" % e)
            raise Refused("viveflow_unavailable", 503)
        path = answer.get("path")
        if status != 200 or not isinstance(path, str) or not LAUNCH_PATH.match(path):
            sys.stderr.write("[auth] ViveFlow gave no launch code: HTTP %d\n" % status)
            raise Refused("viveflow_unavailable", 503)
        if user["source"] != "local":
            self._opened[user["username"]] = self.clock()
        return {"path": path, "expires_in": answer.get("expires_in"), "port": self.port}

    def end_sessions(self, username):
        """Note the end of an account's ViveFlow sessions; the worker sends it at once."""
        user = self.store.get_user(username)
        if user is None:
            self.wake()  # deleted: the account is disabled there
            return
        self.store.viveflow_end(self._name(user))
        self.wake()

    def wake(self):
        self._wake.set()

    # -- the worker --------------------------------------------------------------
    def _end_queued(self):
        for name in self.store.viveflow_ending():
            self._end(name)
            self.store.viveflow_ended(name)

    def _wanted(self):
        """{ViveFlow name: (role, display name)} of the accounts that may use it now."""
        wanted = {}
        for username in self.store.usernames():
            role = self.role_of(username)
            user = self.store.get_user(username) if role else None
            if user is None or user["status"] != "active":
                continue
            if user["source"] != "local":
                if self.clock() - self._opened.get(username, 0) >= SESSION_SECONDS:
                    continue
                try:
                    user = self.directory_user(user)
                except Exception:  # noqa: BLE001 - refused or not reachable: closed until the next launch
                    self._opened.pop(username, None)
                    continue
                role = self.role_of(username)
                if role is None:
                    continue
            wanted[self._name(user)] = (role, user["display_name"])
        return wanted

    def reconcile(self):
        """Make ViveFlow's accounts match the box's. Raises Unavailable."""
        with self._lock:
            self._end_queued()
            _, answer = self.client.call("GET", USERS)
            wanted = self._wanted()
            for row in answer.get("users") or []:
                name = row.get("username")
                if not name or row.get("source") != "integration" or row.get("breakglass"):
                    continue
                if name not in wanted:
                    if not row.get("disabled"):
                        self.client.call("DELETE", user_path(name))
                    continue
                role, display_name = wanted.pop(name)
                if (row.get("role"), row.get("display_name") or "", bool(row.get("disabled"))) \
                        != (role, display_name, False):
                    self._put(name, role, display_name)
                    if row.get("role") != role:
                        # A running session would keep the rights it started with.
                        self._end(name)
            refused = [name for name, (role, display_name) in sorted(wanted.items())
                       if self._put(name, role, display_name) != 200]
        self._report("%d account(s) not accepted (the licence's user limit?)" % len(refused) if refused else None)

    def _report(self, problem):
        if problem != self._problem:
            sys.stderr.write("[auth] ViveFlow accounts: %s\n" % (problem or "in step"))
            self._problem = problem

    def run(self, stop):
        """Until `stop` (an Event) is set."""
        while not stop.is_set():
            self._wake.clear()
            try:
                self.reconcile()
            except Unavailable as e:
                self._report("not reachable (%s)" % e)
            except Exception as e:  # noqa: BLE001 - the worker must outlive one bad round
                self._report("failed: %s: %s" % (type(e).__name__, e))
            self._wake.wait(INTERVAL_SECONDS)
