# Authentication service (E27 S3, standalone mode)

In standalone mode (`ADAPTER_INTEGRATION=standalone`) the box has no ViVeSecBox
to vouch for its users, so it authenticates them itself: local users with a
password and a TOTP authenticator app, and Active Directory users (S6) whose
password the directory checks, also with a TOTP app on the box.

```text
Browser ──HTTPS──▶ nginx ──▶ web UI server (login gate, S4) ──loopback, service key──▶ auth_service
                                      │                                                    │
                                      └──loopback, JWT (VVS-Identity)──▶ adapter ◀── same HS256 key file
```

Pure standard-library Python (`ThreadingHTTPServer`, `sqlite3`, `hashlib.scrypt`,
`ssl`), like the adapter. The LDAP client is a small one of our own
(`ldap_client.py`), so the service has no `requirements.txt` and installs
offline as it is.

| File | Purpose |
| --- | --- |
| `service.py` | HTTP front: loopback only, `X-Auth-Service-Key` required, JSON in/out |
| `auth.py` | Login, sessions, identity tokens, password change, administration |
| `store.py` | SQLite: users, sessions, login challenges, event log |
| `passwords.py` | scrypt hashing (N=2^15, r=8, p=1) and the password policy |
| `totp.py` | RFC 6238 (SHA-1, 6 digits, 30 s, ±1 step), replay protection |
| `tokens.py` | HS256 JWT signing, key files |
| `directory.py` | Active Directory login: lookup, nested groups, user bind, group map (S6) |
| `ldap_client.py` | Minimal LDAP v3 client: LDAPS / StartTLS, certificate pinning, bind, search |
| `config.py` | `AUTH_*` settings |
| `clock.py` | Kernel clock synchronisation state for the administration page (S7) |
| `manage.py` | Administration from the box's shell |
| `samba_ad/` | Samba AD test domain controller (development and tests only, not in the image) |

## Login

1. `POST /auth/login {username, password, client}`: the password step. The
   answer is a challenge for the second step: `step: "totp"` for an enrolled
   user, or `step: "enroll"` with a new `totp_secret` and its `otpauth_uri` (the
   QR code) on the first login and after an administrator reset. There is no
   password-only login.
2. `POST /auth/login/totp {challenge, code, client}`: the code. The answer
   carries the session secret (for the `HttpOnly` cookie the web UI server
   sets) and `password_change_required` when the password is temporary.
3. `POST /auth/token {session}`: a short-lived identity token for the adapter
   (default 5 minutes, never beyond the session). The web UI server caches it
   until it expires and sends it in `VVS-Identity` with `VVS-User` = `sub`.
   While the password is temporary only `/auth/me`, `/auth/password` and
   `/auth/logout` work.

Token claims: `iss`, `aud`, `sub` and `upn` (the username), `name`, `groups`,
`roles`, `drives` (the rooms the user may search), `sid` (the public session
handle, never the cookie secret), `iat`, `nbf`, `exp`, `jti`. They are minted
from the current user record, so a change of roles or rooms applies at the next
token.

The full endpoint list is in the `service.py` docstring.

## Directory login: Active Directory (S6)

With `AUTH_LDAP_URLS` set, a name that is not a local user is looked up in
Active Directory. The box never stores or sees more of the directory than it
needs:

1. It binds with a **read-only service account** (`AUTH_LDAP_BIND_DN`, password
   in `AUTH_LDAP_BIND_PASSWORD_FILE`) and finds the user by `sAMAccountName`
   (or `userPrincipalName`) below `AUTH_LDAP_BASE_DN`. A disabled account is
   refused.
2. For every group of the group map it asks whether the user is a member,
   **directly or through nested groups** (`member:1.2.840.113556.1.4.1941:=`,
   `LDAP_MATCHING_RULE_IN_CHAIN`).
3. It **binds as the user** with the typed password: the directory checks it,
   with its own lockout, expiry and "must change" rules. An empty password is
   never sent (LDAP would take it as an anonymous bind that "succeeds").
4. Groups map to roles, roles to rooms (`AUTH_LDAP_MAP_FILE`). A user in none of
   the mapped groups cannot sign in.

Then the TOTP step follows exactly as for a local user (enrolment on the first
login, the secret stays on the box). The box keeps a `source: "ldap"` record
for the TOTP secret, the lockout counter and the sessions; it has no password.
Its token carries the mapped group names, roles and rooms.

| Rule | Behaviour |
| --- | --- |
| Encryption | `ldaps://` or `ldap://` with StartTLS (always); TLS 1.2 or newer; no plain-text bind exists |
| Server trust | `AUTH_LDAP_TLS_PINS` (SHA-256 of the DC certificate, self-signed is fine) and/or `AUTH_LDAP_CA_FILE` (chain + host name). Checked right after the handshake, before the first bind. An unpinned certificate is refused and logged with its fingerprint. |
| Name clash | A local user always wins; a directory account cannot take over a local name. |
| Refusals | Unknown, disabled, wrong password, locked/expired in AD, no mapped group: `invalid_credentials`, with the reason in the event log (`directory_*`). A wrong password counts towards the box's lockout once the record exists; while locked locally the directory is not asked. |
| Outage | A new login needs the directory: `directory_unavailable` (503). Running sessions are re-checked every `AUTH_LDAP_REFRESH_SECONDS` (300); during an outage they keep the last answer for `AUTH_LDAP_MAX_STALE_SECONDS` (900), then fail closed (503) until the directory answers. |
| Removal | A user the refresh finds disabled, deleted or in no mapped group loses every session at once (`directory_access_ended`). Changed groups change the roles and rooms of the next token. |
| Configuration | An unusable setting (no pin and no CA, bad URL, missing base or service DN) switches the directory off as `invalid`: directory users get 503, **local users, including the emergency administrator, still sign in**. A missing or invalid group map or service password fails the directory logins closed. `/auth/health` shows `directory: off / ready / invalid`. |
| Administration | Password, display name, roles, groups and rooms of a directory user are owned by AD and the group map (`managed_by_directory`). The box's administrator can suspend, delete, unlock and reset the TOTP. Directory switched off: its users cannot sign in, their sessions end at the next refresh. |

Group map (`manage.py ldap-map import FILE`, validated before it is written):

```json
{
  "groups": [
    {"dn": "CN=AIBox-Admins,OU=Groups,DC=bv,DC=local", "name": "aibox-admins", "roles": ["admin"]},
    {"dn": "CN=AIBox-Analysts,OU=Groups,DC=bv,DC=local", "roles": ["analyst"]}
  ],
  "roles": {
    "admin": ["/storage/drives/cases/", "/storage/drives/hr/"],
    "analyst": ["/storage/drives/cases/"]
  }
}
```

`name` is the group name in the token (the adapter's `group:` ACL principals);
it defaults to the group's CN and must be letters, digits, space and `_.@-`.
Every role a group grants must be listed under `roles` (its rooms may be
empty). The `admin` role makes the user a box administrator.

Setup on the box (the service account needs read access only):

```bash
docker exec vivesec-auth python /app/auth_service/manage.py ldap-cert ldaps://dc01.bv.local
#   compare the fingerprint with the certificate on the domain controller
export AUTH_LDAP_URLS=ldaps://dc01.bv.local,ldaps://dc02.bv.local
export AUTH_LDAP_TLS_PINS=<fingerprint dc01>,<fingerprint dc02>
export AUTH_LDAP_BASE_DN="DC=bv,DC=local" AUTH_LDAP_BIND_DN="CN=svc-aibox,OU=Service,DC=bv,DC=local"
python3 auth_deploy.py deploy <source-dir>       # passes the AUTH_* settings to the container
docker exec -i vivesec-auth python /app/auth_service/manage.py ldap-password --password-stdin
docker exec -i vivesec-auth python /app/auth_service/manage.py ldap-map import - < ldap-groups.json
docker exec vivesec-auth python /app/auth_service/manage.py ldap-check some.user
```

`ldap-check` binds with the service account, reports whether every mapped group
exists and what a user would get, without any user password. The DC must be
reachable from the box (TCP 636, or 389 for StartTLS); the box's clock must be
synchronised anyway (TOTP).

## Login gate in the web UI server (S4)

With `ADAPTER_INTEGRATION=standalone` the box-hosted web UI server
(`src/lib/auth/gate.server.ts`, in front of every request in `src/server.ts`)
is the only caller of this service:

| Browser | Gate |
| --- | --- |
| `GET /auth/session` | who is signed in; issues the CSRF cookie |
| `POST /auth/login {username, password}` | password step; the challenge goes into an `HttpOnly` cookie, never to the page. On the first login the answer carries the TOTP secret and the QR code as a module matrix (drawn as SVG). |
| `POST /auth/login/totp {code}` | code step; sets the session cookie |
| `POST /auth/password {current_password, new_password}` | password change |
| `POST /auth/logout` | ends the session here and in the service |
| pages `/login`, `/password` | sign-in, TOTP enrolment, password change (EN/HU/DA/DE) |

- Cookies: `__Host-aibox_session` (session secret) and `__Host-aibox_login`
  (pending challenge, 5 minutes) are `HttpOnly; Secure; SameSite=Strict;
  Path=/`. `__Host-aibox_csrf` is readable by the page: every state-changing call
  (`/auth/*` and `/api/v1/*`) must send it back in `X-AIBox-CSRF`, and a foreign
  `Origin` or `Sec-Fetch-Site` is refused. A new CSRF token is issued at login and
  logout.
- Without a session every page redirects to `/login` and every `/api/v1` call
  answers `401 login_required` (`X-AIBox-Auth: login`, which sends the page to
  the login form). While the password is temporary, pages redirect to
  `/password` and the API answers `403 password_change_required`.
- `/api/v1` calls are relayed with `VVS-Identity` (the cached token, renewed 30 s
  before it expires), `VVS-User` = `sub`, and `VVS-Drive` = the room the page
  picked (`X-Demo-Drive`) if the token grants it, else the first granted room;
  without rooms no `VVS-Drive` is sent. Every identity header, cookie and
  `Authorization` header from the browser is dropped. The room picker of the UI
  lists the token's rooms (`/api/v1/ui/demo-config`).
- `client`: the last `X-Forwarded-For` entry when the peer is loopback (nginx
  overwrites it, the Tailscale relay appends), else the peer address.
- `AUTH_URL` must be a loopback `http://` URL and `AUTH_SERVICE_KEY_FILE`
  readable, otherwise nobody can sign in. An unknown `ADAPTER_INTEGRATION`
  keeps the gate on.

In `vivesecbox` mode the gate only answers `GET /auth/session` with
`{"standalone": false}`; the embedded UI bundle never calls it.

## Administration page (S7)

An administrator (role `admin`) opens `/admin` from the account menu. The gate
serves the page only to administrators (others are sent to `/`) and relays
`POST /auth/admin/<action>` to this service for an allowlist of actions, with
the CSRF check, the session from the cookie and the client address it saw
(whatever the browser put into `session` or `client` is overwritten). The
service checks the admin role again on every call. After a successful change
of a user the gate drops that user's cached token, and after a new group map
those of every directory user, so roles, rooms and suspensions apply at the
next request instead of when the token expires.

| Tab | Backend | What it does |
| --- | --- | --- |
| Overview | `/auth/admin/system`, adapter `/api/v1/ui/admin/system` | The box time compared with the browser's clock (half the round trip), the kernel clock state (`clock.py`: `adjtimex` read-only, works in the container: synchronised / not / unknown), the virus definitions' age (`ADAPTER_CLAMAV_MAX_AGE_DAYS`), the directory state, the permission rules file. Anything not fine also puts a dot on the account menu. |
| Users | `/auth/admin/users/*` | List (with live session counts and `vvs_users`, the ViVeSecBox users the tunnel map signs in as that account; the map itself is changed with `manage.py tunnel-map`), create (generated temporary password), edit display name, roles, groups and rooms (rooms are chosen from the adapter's room list; roles and groups are stored in lower case, like the adapter's `group:` principals, and a group saved earlier in upper case counts as unchanged until it really changes), suspend / reactivate, unlock, new password, reset the TOTP, delete. Directory users: suspend, unlock, TOTP reset and delete only. |
| Rooms and permissions | adapter `/api/v1/ui/admin/*` | See [adapter README](../adapter/README.md#administration-e27-s7). |
| AD groups | `/auth/admin/directory*` | Settings without secrets, the group map editor, and a test: service account bind, whether each mapped group exists, what a user would get. |
| Event log | `/auth/admin/events`, adapter `/api/v1/ui/admin/events` | Sign-in and administrative events (filter by user, paging with `before`), and the file store's events. |

The group map is saved with `POST /auth/admin/directory/map {map, base}`:
validated like `manage.py ldap-map import` (a refusal carries a `message` for the
administrator), written atomically and owner-only in its normalised form, and
refused with `409 map_changed` when the file changed since the page read it
(`base` is the `map_version`, the SHA-256 of the file, `none` when missing). Every
directory user's next request then asks the directory again (the outage grace
period does not grow). `manage.py ldap-map import` writes the same normalised
form. Connection settings and the service account password stay shell-only.

## Sign-in through the ViVeSecBox tunnel (Matrix on a Spark, E07)

The Matrix AI on a DGX Spark is not paired with the ViVeSecBox, but the
ViVeSecBox embeds the UI and relays its calls under `/api/v1/matrix/`. The
tunnel gateway (`matrix_tunnel/gateway.py`, see `scripts/spark/README.md`)
accepts them only after the tunnel front verified the ViVeSecBox client
certificate, and asks this service for a token:

```http
POST /auth/tunnel/token   X-Auth-Service-Key + X-Auth-Tunnel-Key
{"vvs_user": "<VVS-User>", "vvs_session": "<VVS-Session>"}
-> {"token": ..., "expires_at": ..., "user": {...}}
```

- Off unless `AUTH_TUNNEL_KEY_FILE` is set (404); a set but unusable key file
  keeps it off and the service logs why. Both keys are needed, so the web UI
  server cannot mint tokens without a session.
- Only an identity mapped to an active local user gets a token
  (`AUTH_TUNNEL_USERS_FILE`, `{"<VVS-User>": "<username>"}`, read again
  when it changes; missing or invalid maps nobody). A refusal is
  `403 tunnel_user_unknown` and a `tunnel_refused` event.
- With `AUTH_TUNNEL_AUTOCREATE=analyst` (the Spark installer's default) an
  unmapped identity gets its own user on its first visit: `vvs-<10 hex of the
  sha256 of the VVS-User>`, role analyst, the rooms of
  `AUTH_TUNNEL_DEFAULT_DRIVES` (default none), no password (tunnel only),
  and the mapping is written (`tunnel_user_created` event). Without default
  rooms it sees no document until an administrator gives it rooms. Deleting or suspending it keeps the
  identity out; at most `AUTH_TUNNEL_AUTOCREATE_MAX` (500) users are created.
- `tunnel-map promote <VVS-User>` makes that ViVeSecBox user an administrator
  (its `vvs-` user, created when needed).
- With `AUTH_TUNNEL_OWNER_ADMIN=on` (the Spark installer's default) the gateway
  passes `"owner": true` when the request carried `VVS-Permissions` naming
  `owner` (the ViVeSecBox owner's tunnel). That identity then gets its user
  like with autocreate (also when autocreate is off) and the admin role on
  every token request (`tunnel_owner_admin` event when it was added). A former
  owner keeps the role until an administrator removes it; a deleted or
  suspended owner stays refused; a directory user's roles are not changed.
- The administration page inside the Matrix app (E07b) calls
  `/auth/admin/<action>` through the gateway with both keys and
  `{"vvs_user": ...}` instead of `session`. The actor is the active local
  user that identity is mapped to, read again on every call, and it must hold
  the admin role (`403 forbidden`); an unmapped identity is
  `403 tunnel_user_unknown` and is never created by such a call. A `session`
  in that body is ignored, and a call with the service key alone never reads
  `vvs_user`. The gateway sets `vvs_user` and `client` (the browser's address
  the front saw) and, after a change of users or of the group map, drops its
  cached tokens.
- The token is the web login's token for that user (its roles, groups and
  rooms), with `sid = tunnel-<hash of VVS-User and VVS-Session>` and
  `amr = ["vivesecbox-tunnel"]`. The ViVeSecBox sign-in stands in for the
  password and the TOTP code; whether that is acceptable is a customer decision.
- A token of the paired app (`AUTH_PAIRED_APPS`, the app switcher of the Matrix
  tunnel) names the ViVeSecBox user (`vvs_user`) when that user's own link names
  this identity, or with `AUTH_TUNNEL_PAIRED_BOX=on` (default off; the Spark
  installer sets it when `MATRIX_TUNNEL_PKI=paired`, i.e. the tunnel front checks
  the paired ViVeSecBox's certificate, so the tunnel identity is that box's user).
  The paired adapter then asks the ViVeSecBox which drives that user reaches
  (its box probe), as on its own tile; a main token never carries it.

```bash
docker exec -it vivesec-auth python /app/auth_service/manage.py tunnel-map set <VVS-User> anna
docker exec -it vivesec-auth python /app/auth_service/manage.py tunnel-map show
docker exec -it vivesec-auth python /app/auth_service/manage.py tunnel-map remove <VVS-User>
docker exec -it vivesec-auth python /app/auth_service/manage.py tunnel-map promote <VVS-User>
```

## Apps and the ViVeSecBox link (P3, Office AI on a Spark)

One auth service serves every app of the box: `main` (the Matrix AI) always,
others by `AUTH_APPS` (the Spark installer: `office`). An account (name,
password, 2FA, status, groups) is the box's; its roles and rooms belong to
each app separately (`app_grants`). A database from before P3 moves its
roles and rooms into `main` once, at the first start.

- The web UI server passes `app` with `/auth/me`, `/auth/token` and the admin
  calls. A token is for one app: `aud` is `AUTH_JWT_AUDIENCE` for main and
  `<AUTH_JWT_AUDIENCE>-<app>` for the others, with an `app` claim and that
  app's roles and rooms. An account without that app gets `403 app_forbidden`
  (`/auth/me` answers `member: false`, the UI shows a no-access page).
- An app's administrator (role `admin` there) lists, creates and edits the
  members of that app only. Changes of the account itself (status, name,
  groups, password, 2FA, unlock, deletion) need the admin role in every app of
  the account (`403 account_level`); `manage.py` is the box's root and may
  make them. A name or groups sent unchanged (the edit form sends them with
  every save) are no change of the account. The user list carries
  `account_admin_missing`, the account's apps where the caller is no
  administrator, so the page can say so before saving. `grant` / `revoke` add or take an app of an existing account; the
  last app taken ends its sessions. The directory settings and group map are
  the main administrator's (the group map writes main roles and rooms). The
  last administrator of each app stays.
- The event log is per app: the events of that app, and the account-level
  ones of its members; main also sees those of unknown names.

`AUTH_PAIRED_APPS` (`office`) names the app paired with a ViVeSecBox. Its
adapter's mTLS channel (the tile on the ViVeSecBox) names the ViVeSecBox user
of every request; that user gets the same local account the Matrix tunnel signs
it in as, without a code:

- `/auth/link/account {vvs_user, app, owner?}` answers the account the tunnel
  map gives that identity, as the app sees it (`username`, `display_name`,
  `roles`, `groups`, `drives`). An unmapped identity gets its `vvs-<hash>`
  account like in the tunnel: with `AUTH_TUNNEL_AUTOCREATE` (its roles, no
  rooms in the paired app) or, as the owner with `AUTH_TUNNEL_OWNER_ADMIN=on`,
  role analyst plus admin in that app. The adapter adds the account's roles,
  groups and rooms to the ViVeSecBox user (its drives stay the ViVeSecBox's).
  A suspended, deleted or non-member account answers `username: null`.
- `/auth/link/principal {username, app}` answers a local account of the paired
  app without a session or a token, for a web account's scheduled task (the
  adapter asks it at every run): `state` (`active`, `suspended`, or `revoked`
  when the account left the app or the directory no longer lets it in) and,
  while active, its `roles`, `groups`, `drives` and linked `vvs_user` -- what
  its next token would carry. An unknown name answers `404 user_not_found`;
  an unreachable directory past its grace answers 503 (the run waits).
  With the **principal key** instead (`AUTH_PRINCIPAL_KEY_FILE`, sent in the same
  `X-Auth-Link-Key` header) it answers the accounts of an app of
  `AUTH_PRINCIPAL_APPS` (the Matrix, `main`: its scheduled runs); another app is
  `404 not_principal_app`. The principal key opens no other call; the Spark
  installer creates `principal.key`, sets `AUTH_PRINCIPAL_APPS=main` and mounts
  the key into the Matrix adapter only.
- An automatic `vvs-` account joins each app it reaches once (main: with the
  default rooms), also when the other app created it; `auto_grants` remembers
  this, so an app an administrator revoked is not given back. Accounts made
  before this marker joined main; their earlier revokes stay.
- The paired adapter makes `/auth/admin/<action>` calls of the paired app with
  the link key alone and `{"vvs_user": ..., "app": "office"}`: the actor is
  that identity's account, which must hold the admin role there (like the
  tunnel gateway's admin calls; the directory calls stay main's).

The link codes are off unless `AUTH_LINK_CODES=on` (`403 link_codes_off`).
With them a local user can link its account to its own ViVeSecBox user:

1. The local user asks for a code in the web UI: `/auth/link/start` (shown as
   `XXXX-XXXX`, valid `AUTH_LINK_CODE_SECONDS` = 10 minutes, one open code).
2. The ViVeSecBox user types it in the AI opened from the ViVeSecBox (the mTLS
   channel). The paired adapter asks `/auth/link/preview` and shows whose
   account it is; after an explicit approval `/auth/link/confirm` makes the
   link and writes the tunnel map entry (`AUTH_TUNNEL_USERS_FILE`) unless an
   administrator mapped that identity already. An entry pointing at the
   identity's own `vvs-` account is replaced (and comes back when the link is
   removed). Wrong codes are throttled (5 per ViVeSecBox user and 50 per box
   in 15 minutes).
3. The local user's tokens for that app then carry `vvs_user`: the adapter
   gives it that ViVeSecBox user's drives (its entitlements, read on every
   request). The adapter asks `/auth/link/rooms` for the linked user's local
   rooms and shows them to the ViVeSecBox user read-only.

The preview, confirm, rooms, account and principal calls take only the link key
(`X-Auth-Link-Key`, `AUTH_LINK_KEY_FILE`, created by `manage.py init`); without
a configured key they do not exist (404). The link holds only while the tunnel
map agrees. The user removes it (`/auth/link/remove`, also with the codes off)
or an administrator does (`/auth/admin/users/unlink`); a password or 2FA reset,
revoking the paired app and deletion remove it too. No call lets an
administrator make a link.

```bash
docker exec -it vivesec-auth python /app/auth_service/manage.py grant anna --app office --role analyst
docker exec -it vivesec-auth python /app/auth_service/manage.py list-users --app office
docker exec -it vivesec-auth python /app/auth_service/manage.py revoke anna --app office
```

## Security properties

- Listens on loopback only (`AUTH_HOST` must be a loopback address or the
  service does not start), and answers only callers that present the service
  key. Request bodies are never logged.
- Session and challenge secrets are stored as SHA-256 hashes; the session
  secret never appears in a token or in the event log.
- An unknown user, a wrong password and a locked account all answer
  `invalid_credentials` after the same scrypt work. The name typed for an
  unknown user is not logged, because people sometimes type their password there.
- `AUTH_LOCKOUT_THRESHOLD` failures in a row (wrong passwords and wrong codes
  together) lock the account for `AUTH_LOCKOUT_SECONDS`; while locked the
  password is not even checked. The per-client throttle
  (`AUTH_CLIENT_MAX_FAILURES` per `AUTH_CLIENT_WINDOW_SECONDS`) stops password
  spraying across accounts.
- A TOTP code is accepted once: the last used time step is stored and the update
  is conditional, so two parallel requests cannot both use one code. A challenge
  is single-use, expires after 5 minutes and is dropped after 5 wrong codes.
- Sessions end after `AUTH_SESSION_IDLE_SECONDS` without activity and after
  `AUTH_SESSION_MAX_SECONDS` in any case. Suspension, deletion, a TOTP reset or
  a password reset ends every session of the user; a password change ends the
  user's other sessions.
- The last active administrator cannot be deleted, suspended or demoted.
- The event log (`/auth/admin/events`, `manage.py events`) records logins,
  failures with their reason, lockouts, enrolments, resets, password changes and
  every administrative change with its actor and client address. It holds no
  password, code, secret or token.

Known limits, by decision (plan 1.1): no recovery codes yet. A user who loses
the phone needs an administrator (`reset-totp`). The TOTP secrets are stored as
they are in `auth.db`, so the data directory belongs on the encrypted volume
(E05). After logout an already issued token stays valid until it expires (at
most `AUTH_TOKEN_TTL_SECONDS`); the gate drops its cached copy at logout, so
this matters only for a token copied out of the box. A suspension or reset
reaches the gate's cached token within the same time. A directory user disabled
in AD keeps a running session until the next refresh (at most
`AUTH_LDAP_REFRESH_SECONDS`, plus the token lifetime). The answer time of a
directory login may tell an existing directory account from an unknown one
(the directory is asked one more time); the answer itself does not.

## Setup on the box

On a box with docker, `scripts/jetson/standalone/auth_deploy.py` does all of
it (see the [standalone README](../scripts/jetson/standalone/README.md)):

```bash
python3 auth_deploy.py deploy <source-dir>    # tests, image vivesec-auth, /data/auth, container
docker exec -it vivesec-auth python /app/auth_service/manage.py create-user admin --role admin --temporary
python3 auth_deploy.py enable                 # adapter + web UI -> standalone
```

By hand, outside docker:

```bash
python auth_service/manage.py init                      # /data/auth: keys (0600) and the database
python auth_service/manage.py create-user admin --role admin
python auth_service/service.py                          # 127.0.0.1:8097
```

The adapter verifies the tokens with:

```text
ADAPTER_INTEGRATION=standalone
ADAPTER_IDENTITY_MODE=require
ADAPTER_DIRECTORY=token
ADAPTER_IDENTITY_ALGORITHMS=HS256
ADAPTER_IDENTITY_HS256_SECRET_FILE=/data/auth/identity-hs256.key   # mounted read-only
ADAPTER_IDENTITY_ISSUER=vivesec-aibox-auth
ADAPTER_IDENTITY_AUDIENCE=vivesec-aibox-adapter
```

Administration from the shell (`manage.py --help`): `create-user`,
`update-user`, `reset-totp`, `unlock`, `reset-password`, `suspend`,
`activate`, `delete-user`, `list-users`, `events`; for the directory
`ldap-cert`, `ldap-password`, `ldap-map import|show` and `ldap-check`.
Passwords are read from the terminal or with `--password-stdin`, never from the
command line.

Every parameter is in [`CONFIGURATION.md`](../CONFIGURATION.md)
(Authentication service section).

## Tests

```powershell
Push-Location auth_service; python -m unittest discover -p "*_test.py"; Pop-Location
```

`auth_test.py` checks the issued tokens with the adapter's own verifier
(`adapter/identity.py`), so a contract change on either side fails the tests.
`admin_test.py` covers the administration backend (clock, group map editing,
directory test, session counts, event paging).

`gate_e2e_test.py` runs the login gate end to end: this service, the built web
UI server (`node .output/server/index.mjs`) and a stub adapter that verifies the
token with the adapter's verifier. It covers redirects, CSRF and origin checks,
cookie flags, enrolment with the QR code, the temporary password, the relayed
identity and room, dropped browser headers, logout and session replay, and the
administration relay (CSRF, admin-only page and calls, the overwritten session,
the dropped token cache). It needs
Node.js and `npm run build`, so it is skipped unless asked for:

```powershell
npm run build
$env:AIBOX_GATE_E2E = "1"
Push-Location auth_service; python -m unittest gate_e2e_test; Pop-Location
```

`ldap_client_test.py` runs the protocol against a scripted server and the TLS
checks (StartTLS, LDAPS, pin, CA + host name) against a local TLS server with
certificates made by `openssl` (skipped without it). `directory_test.py` covers
the directory login and the refresh with a fake domain.

`samba_ad_test.py` runs against a real Samba Active Directory: LDAPS and
StartTLS, the pin, nested groups, a non-ASCII DN, disabled and ungrouped
accounts, a wrong password, and a full login with TOTP and a token the adapter
accepts. It needs the test domain controller (docker; development box):

```bash
python3 samba_ad/samba_ad.py start     # AIBOX.TEST on 127.0.0.1:1636 (LDAPS) and :1389 (StartTLS)
AIBOX_SAMBA_CREDENTIALS=~/standalone/samba-ad/credentials.json python3 -m unittest samba_ad_test
python3 samba_ad/samba_ad.py env       # AUTH_LDAP_* for pointing a test box at it
python3 samba_ad/samba_ad.py map admin=/storage/drives/a/ analyst=/storage/drives/b/
python3 samba_ad/samba_ad.py remove    # container and domain
```

The test domain: `alice` (in `Team-A`, which is in `AIBox-Analysts`: nested),
`bob` (`AIBox-Admins`), `carol` (disabled), `dave` (no group), service account
`svc-aibox`; the generated passwords are in the credentials file (0600). It
runs unprivileged (`xattr_tdb` instead of security xattrs) and only on
loopback. Never point a production box at it.

## ViveFlow sign-in

With `AUTH_VIVEFLOW_URL` (loopback) and `AUTH_VIVEFLOW_KEY_FILE` the service signs the box's
accounts in to ViveFlow, AI1Q's SuperAgent (`viveflow.py`). Who may use it is a role in any app:
`viveflow`, or `viveflow-admin` for its administrator.

- `/auth/viveflow/launch {session}` gives a one-time path (60 seconds) that opens a ViveFlow
  session, and its HTTPS port (`AUTH_VIVEFLOW_PORT`). With the tunnel key as well,
  `{vvs_user}` does the same for the account that ViVeSecBox user is mapped to. Refusals:
  `viveflow_forbidden` (no role), `viveflow_license` (its user limit), `viveflow_unavailable`.
- A worker compares ViveFlow's accounts with the box's after every change and every 30 seconds:
  without the role, suspended or deleted here means disabled there, which ends the sessions. The
  end of the last session here and a password or 2FA reset end them too; that wish is kept in
  the database until ViveFlow was told.
- ViveFlow keeps the files of a deleted account under its name, so every account gets a name of
  its own there (table `viveflow_names`) and none is given out twice.
- A directory (AD) account is enabled there for 12 hours from its last start of ViveFlow, and
  only as long as the directory lets it in.
