"""Configuration of the authentication service, from AUTH_* environment
variables. An invalid or out-of-range number falls back to its default with a
warning; the defaults are the strict values. A listen address other than
loopback stops the service: only the web UI server on the same box may talk
to it.
"""
import os
import re
import sys


class ConfigError(Exception):
    """The configuration is not usable; the service must not start."""


# name: (default, minimum, maximum)
NUMBERS = {
    "AUTH_PORT": (8097, 1, 65535),
    "AUTH_TOKEN_TTL_SECONDS": (300, 30, 3600),
    "AUTH_SESSION_IDLE_SECONDS": (1800, 60, 86400),
    "AUTH_SESSION_MAX_SECONDS": (43200, 300, 604800),
    "AUTH_LOCKOUT_THRESHOLD": (5, 3, 20),
    "AUTH_LOCKOUT_SECONDS": (900, 60, 86400),
    "AUTH_PASSWORD_MIN_LENGTH": (12, 10, 128),
    "AUTH_CLIENT_MAX_FAILURES": (20, 5, 1000),
    "AUTH_CLIENT_WINDOW_SECONDS": (900, 60, 86400),
    "AUTH_LDAP_TIMEOUT_SECONDS": (5, 1, 60),
    "AUTH_LDAP_REFRESH_SECONDS": (300, 60, 3600),
    "AUTH_LDAP_MAX_STALE_SECONDS": (900, 60, 86400),
    "AUTH_TUNNEL_AUTOCREATE_MAX": (500, 0, 10000),
    "AUTH_VIVEFLOW_PORT": (0, 0, 65535),
}
# A ViVeSecBox user without a mapping gets a local user with these roles and no rooms.
TUNNEL_AUTOCREATE_MODES = {"off": None, "analyst": ("analyst",)}

DEFAULT_DATA_DIR = "/data/auth"
DEFAULT_ISSUER = "vivesec-aibox-auth"
DEFAULT_AUDIENCE = "vivesec-aibox-adapter"
DEFAULT_TOTP_ISSUER = "ViVeSec AI Box"
# A login is two steps; the second (TOTP) must follow within this time and
# within this many wrong codes.
CHALLENGE_SECONDS = 300
CHALLENGE_ATTEMPTS = 5
# The apps of the box (P3): `main` (the Matrix AI) always, others by AUTH_APPS.
MAIN_APP = "main"
APP_RE = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
# A ViVeSecBox link code (auth.link_start) is valid this long.
LINK_CODE_SECONDS = 600


def is_loopback(host):
    host = (host or "").strip().lower()
    return host == "localhost" or host == "::1" or host.startswith("127.")


class Settings:
    def __init__(self, **values):
        self.host = values.get("host", "127.0.0.1")
        self.port = values.get("port", NUMBERS["AUTH_PORT"][0])
        self.data_dir = values.get("data_dir", DEFAULT_DATA_DIR)
        self.service_key_file = values.get("service_key_file") or os.path.join(self.data_dir, "service.key")
        self.jwt_secret_file = values.get("jwt_secret_file") or os.path.join(self.data_dir, "identity-hs256.key")
        self.db_path = os.path.join(self.data_dir, "auth.db")
        self.jwt_issuer = values.get("jwt_issuer", DEFAULT_ISSUER)
        self.jwt_audience = values.get("jwt_audience", DEFAULT_AUDIENCE)
        self.totp_issuer = values.get("totp_issuer", DEFAULT_TOTP_ISSUER)
        for name, (default, _low, _high) in NUMBERS.items():
            attribute = name[len("AUTH_"):].lower()
            setattr(self, attribute, values.get(attribute, default))
        self.session_idle_seconds = min(self.session_idle_seconds, self.session_max_seconds)
        self.challenge_seconds = values.get("challenge_seconds", CHALLENGE_SECONDS)
        self.challenge_attempts = values.get("challenge_attempts", CHALLENGE_ATTEMPTS)
        # Directory (AD) login, E27 S6: off without URLs.
        self.ldap_urls = list(values.get("ldap_urls") or [])
        self.ldap_tls_pins = list(values.get("ldap_tls_pins") or [])
        self.ldap_ca_file = values.get("ldap_ca_file") or ""
        self.ldap_bind_dn = values.get("ldap_bind_dn") or ""
        self.ldap_bind_password_file = values.get("ldap_bind_password_file") \
            or os.path.join(self.data_dir, "ldap-bind.password")
        self.ldap_base_dn = values.get("ldap_base_dn") or ""
        self.ldap_user_attribute = values.get("ldap_user_attribute") or "sAMAccountName"
        self.ldap_map_file = values.get("ldap_map_file") or os.path.join(self.data_dir, "ldap-groups.json")
        self.ldap_max_stale_seconds = max(self.ldap_max_stale_seconds, self.ldap_refresh_seconds)
        # ViVeSecBox tunnel sign-in (tunnel.py): off without a key file.
        self.tunnel_key_file = values.get("tunnel_key_file") or ""
        self.tunnel_users_file = values.get("tunnel_users_file") \
            or os.path.join(self.data_dir, "tunnel-users.json")
        self.tunnel_autocreate = values.get("tunnel_autocreate", "off")
        self.tunnel_autocreate_roles = TUNNEL_AUTOCREATE_MODES.get(self.tunnel_autocreate)
        # The ViVeSecBox owner (VVS-Permissions: owner) administers the box.
        self.tunnel_owner_admin = values.get("tunnel_owner_admin", False) is True
        # The tunnel front checks the paired app's ViVeSecBox (MATRIX_TUNNEL_PKI=paired), so a
        # tunnel identity is that box's user: a paired app's tunnel token names it (vvs_user).
        self.tunnel_paired_box = values.get("tunnel_paired_box", False) is True
        # Rooms every automatically created tunnel user starts with.
        self.tunnel_default_drives = list(values.get("tunnel_default_drives") or [])
        # Apps (P3): main first; a paired app's tokens carry the linked VVS user.
        apps = [MAIN_APP] + [app for app in values.get("apps") or () if app != MAIN_APP]
        self.apps = list(dict.fromkeys(apps))
        self.paired_apps = [app for app in values.get("paired_apps") or () if app in self.apps
                            and app != MAIN_APP]
        # The paired adapter's key for the link calls (/auth/link/preview, confirm, rooms, account).
        self.link_key_file = values.get("link_key_file") or ""
        # Apps (main too) whose adapter asks /auth/link/principal with the principal key only:
        # the account's state and rooms for a scheduled run, nothing else of the link calls.
        self.principal_apps = [app for app in values.get("principal_apps") or () if app in self.apps]
        self.principal_key_file = values.get("principal_key_file") or ""
        self.link_code_seconds = values.get("link_code_seconds", LINK_CODE_SECONDS)
        # The link codes (/auth/link/start, preview, confirm); off: the ViVeSecBox
        # user gets its account through /auth/link/account instead.
        self.link_codes = values.get("link_codes", False) is True
        # ViveFlow (viveflow.py): off without a URL. AUTH_VIVEFLOW_PORT: its HTTPS port for browsers.
        self.viveflow_url = values.get("viveflow_url") or ""
        self.viveflow_key_file = values.get("viveflow_key_file") or ""

    def app_audience(self, app):
        """The `aud` of an app's tokens: AUTH_JWT_AUDIENCE for main, with
        `-<app>` for the others, so one app's adapter refuses another's."""
        return self.jwt_audience if app == MAIN_APP else "%s-%s" % (self.jwt_audience, app)

    @classmethod
    def from_env(cls, env=None, warn=None):
        env = env if env is not None else os.environ
        warn = warn or (lambda message: sys.stderr.write("[auth] config: %s\n" % message))

        def text(name, default):
            return (env.get(name) or "").strip() or default

        values = {}
        for name, (default, low, high) in NUMBERS.items():
            raw = (env.get(name) or "").strip()
            value = default
            if raw:
                try:
                    value = int(raw)
                except ValueError:
                    warn("invalid %s=%r, using %d" % (name, raw, default))
                else:
                    if not low <= value <= high:
                        warn("%s=%d outside %d..%d, using %d" % (name, value, low, high, default))
                        value = default
            values[name[len("AUTH_"):].lower()] = value
        host = text("AUTH_HOST", "127.0.0.1")
        if not is_loopback(host):
            raise ConfigError("AUTH_HOST=%r is not a loopback address; the authentication "
                              "service must only be reachable from the box itself" % host)
        values.update(
            host=host,
            data_dir=text("AUTH_DATA_DIR", DEFAULT_DATA_DIR),
            service_key_file=text("AUTH_SERVICE_KEY_FILE", ""),
            jwt_secret_file=text("AUTH_JWT_SECRET_FILE", ""),
            jwt_issuer=text("AUTH_JWT_ISSUER", DEFAULT_ISSUER),
            jwt_audience=text("AUTH_JWT_AUDIENCE", DEFAULT_AUDIENCE),
            totp_issuer=text("AUTH_TOTP_ISSUER", DEFAULT_TOTP_ISSUER),
            ldap_urls=_list(env.get("AUTH_LDAP_URLS")),
            ldap_tls_pins=_list(env.get("AUTH_LDAP_TLS_PINS")),
            ldap_ca_file=text("AUTH_LDAP_CA_FILE", ""),
            ldap_bind_dn=text("AUTH_LDAP_BIND_DN", ""),
            ldap_bind_password_file=text("AUTH_LDAP_BIND_PASSWORD_FILE", ""),
            ldap_base_dn=text("AUTH_LDAP_BASE_DN", ""),
            ldap_user_attribute=text("AUTH_LDAP_USER_ATTRIBUTE", "sAMAccountName"),
            ldap_map_file=text("AUTH_LDAP_MAP_FILE", ""),
            tunnel_key_file=text("AUTH_TUNNEL_KEY_FILE", ""),
            tunnel_users_file=text("AUTH_TUNNEL_USERS_FILE", ""),
            link_key_file=text("AUTH_LINK_KEY_FILE", ""),
            principal_key_file=text("AUTH_PRINCIPAL_KEY_FILE", ""),
            viveflow_key_file=text("AUTH_VIVEFLOW_KEY_FILE", ""),
        )
        url = text("AUTH_VIVEFLOW_URL", "")
        if url:
            match = re.match(r"^http://(127\.\d+\.\d+\.\d+|localhost):\d{1,5}$", url)
            if match and values["viveflow_key_file"]:
                values["viveflow_url"] = url
            else:
                warn("AUTH_VIVEFLOW_URL needs a loopback http://host:port and AUTH_VIVEFLOW_KEY_FILE; ViveFlow off")
        apps = []
        for raw in _list(env.get("AUTH_APPS")):
            app = raw.strip().lower()
            if APP_RE.match(app):
                apps.append(app)
            else:
                warn("invalid app in AUTH_APPS ignored: %r" % raw)
        if "viveflow" in apps and values.get("viveflow_url"):
            warn("AUTH_APPS already has an app viveflow; ViveFlow off")
            values["viveflow_url"] = ""
        values["apps"] = apps
        paired = []
        for raw in _list(env.get("AUTH_PAIRED_APPS")):
            app = raw.strip().lower()
            if app in apps and app != MAIN_APP:
                paired.append(app)
            else:
                warn("AUTH_PAIRED_APPS entry %r is not a further app of AUTH_APPS; ignored" % raw)
        values["paired_apps"] = paired
        principal = []
        for raw in _list(env.get("AUTH_PRINCIPAL_APPS")):
            app = raw.strip().lower()
            if app in apps or app == MAIN_APP:
                principal.append(app)
            else:
                warn("AUTH_PRINCIPAL_APPS entry %r is not an app of AUTH_APPS; ignored" % raw)
        values["principal_apps"] = principal
        mode = text("AUTH_TUNNEL_AUTOCREATE", "off").lower()
        if mode not in TUNNEL_AUTOCREATE_MODES:
            warn("invalid AUTH_TUNNEL_AUTOCREATE=%r, using off" % mode)
            mode = "off"
        values["tunnel_autocreate"] = mode
        owner = text("AUTH_TUNNEL_OWNER_ADMIN", "off").lower()
        if owner not in ("on", "off"):
            warn("invalid AUTH_TUNNEL_OWNER_ADMIN=%r, using off" % owner)
        values["tunnel_owner_admin"] = owner == "on"
        paired_box = text("AUTH_TUNNEL_PAIRED_BOX", "off").lower()
        if paired_box not in ("on", "off"):
            warn("invalid AUTH_TUNNEL_PAIRED_BOX=%r, using off" % paired_box)
        values["tunnel_paired_box"] = paired_box == "on"
        codes = text("AUTH_LINK_CODES", "off").lower()
        if codes not in ("on", "off"):
            warn("invalid AUTH_LINK_CODES=%r, using off" % codes)
        values["link_codes"] = codes == "on"
        from auth import AuthError, normalize_drive  # auth imports this module
        drives = []
        for raw in _list(env.get("AUTH_TUNNEL_DEFAULT_DRIVES")):
            try:
                drives.append(normalize_drive(raw))
            except AuthError:
                warn("invalid entry in AUTH_TUNNEL_DEFAULT_DRIVES ignored: %r" % raw)
        values["tunnel_default_drives"] = drives
        return cls(**values)


def _list(raw):
    """Comma- or space-separated values."""
    return [item for item in (raw or "").replace(",", " ").split() if item]
