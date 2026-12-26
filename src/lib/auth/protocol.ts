// Names shared by the login gate (gate.server.ts) and the browser code. The
// gate is active in standalone mode (ADAPTER_INTEGRATION=standalone) and on the
// web channel of a paired box (AUTH_GATE=on, P3).

/** HttpOnly session cookie; carries the authentication service's session secret. */
export const SESSION_COOKIE = "__Host-aibox_session";
/** HttpOnly cookie that holds the pending login challenge between the two steps. */
export const LOGIN_COOKIE = "__Host-aibox_login";
/** Readable double-submit CSRF cookie; its value goes back in CSRF_HEADER. */
export const CSRF_COOKIE = "__Host-aibox_csrf";
export const CSRF_HEADER = "X-AIBox-CSRF";
/** Set on a refused /api/v1 call: "login", "password" or "no_access" (the page to go to). */
export const AUTH_SIGNAL_HEADER = "X-AIBox-Auth";

export const LOGIN_PATH = "/login";
export const PASSWORD_PATH = "/password";
/** Shown to a signed-in account that has no access to this app (P3). */
export const NO_ACCESS_PATH = "/no-access";
/** The administration page (E27 S7); only for users with ADMIN_ROLE. */
export const ADMIN_PATH = "/admin";
export const ADMIN_ROLE = "admin";

/** The app the box's first instance serves; the others are further instances (P4). */
export const MAIN_APP = "main";
/** ViveFlow (AI1Q's SuperAgent) in the switcher's list: another program, not an instance. */
export const VIVEFLOW_APP = "viveflow";
/** Behind the web front: opens it for the signed-in account (gate.server.ts). */
export const VIVEFLOW_OPEN_PATH = "/auth/viveflow/open";
/** The web front's cookie that picks the app (`/_app/<id>`), readable by the UI. */
export const WEB_APP_COOKIE = "matrix_app";
/** Set by the web front on every request: the apps it serves, comma separated. */
export const WEB_APPS_HEADER = "X-Matrix-Web-Apps";

/** The apps of the box the user may switch to (P4 app switcher), main first,
 *  and the names the box gives them (MATRIX_APP_LABELS; else the UI's own). */
export type AppSwitch = { apps: string[]; labels: Record<string, string> };

export type GateUser = {
  username: string;
  display_name: string;
  /** "ldap": a directory (AD) user, whose password the directory owns. */
  source: "local" | "ldap";
  roles: string[];
  drives: string[];
};

/**
 * `standalone`: the login gate is on (a standalone box, or the web channel of
 * a paired one). `app`: the app this UI serves; `paired`: it is paired with a
 * ViVeSecBox, so a local account may link itself to its ViVeSecBox user.
 */
export type GateSession =
  | { ok: true; standalone: false }
  | {
      ok: true;
      standalone: true;
      app: string;
      paired: boolean;
      authenticated: false;
    }
  | {
      ok: true;
      standalone: true;
      app: string;
      paired: boolean;
      authenticated: true;
      user: GateUser;
      /** false: the account has no access to this app. */
      member: boolean;
      /** The ViVeSecBox user the account is linked to (paired app only). */
      vvs_link: string | null;
      password_change_required: boolean;
      password_min_length: number;
      /** Behind the web front: the apps the account may switch to; else null. */
      app_switch: AppSwitch | null;
    };

/** A link code for the ViVeSecBox user, shown as XXXX-XXXX. */
export type LinkCode = { ok: true; code: string; expires_at: number };

export type LoginStep =
  | { ok: true; step: "totp" }
  | { ok: true; step: "enroll"; secret: string; account: string; issuer: string; qr: string[] };

export type GateError = { ok: false; error: string };
