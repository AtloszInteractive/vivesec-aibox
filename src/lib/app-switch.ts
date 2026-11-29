// The app this page shows when a box runs more than one (P4: the Matrix AI as
// main, further instances such as the Office AI next to it).
//
// * Through the ViVeSecBox tunnel (the Matrix bootloader) the page asks the
//   tunnel gateway for `apps`, and the choice is kept in local storage: the
//   calls then go to `<matrix prefix>apps/<id>/...` instead of `<matrix prefix>...`.
// * Behind the web front the `matrix_app` cookie picks the UI server, so the
//   page is the one of that app; switching is a link to `/_app/<id>`.
//
// The app is fixed for the life of the page: a switch reloads it. The page
// keeps its room, scope, conversations and drafts per app (appKey).

import { fetchGateSession } from "@/lib/auth/client";
import { MAIN_APP, WEB_APP_COOKIE, type AppSwitch } from "@/lib/auth/protocol";

const APP_RE = /^[a-z][a-z0-9-]{0,31}$/;
const TUNNEL_APP_KEY = "matrix_tunnel_app";

function tunnelPrefix(): string | undefined {
  if (!(globalThis as { frameSocketFetcher?: unknown }).frameSocketFetcher) return undefined;
  return (globalThis as { matrixApiPrefix?: string }).matrixApiPrefix || undefined;
}

/** True inside the Matrix bootloader, where the tunnel gateway does the switching. */
export function viaTunnel(): boolean {
  return Boolean(tunnelPrefix());
}

function tunnelChoice(): string {
  try {
    const saved = window.localStorage.getItem(TUNNEL_APP_KEY);
    return saved && APP_RE.test(saved) ? saved : MAIN_APP;
  } catch {
    return MAIN_APP;
  }
}

/** Whether a switch can last over the reload: a third-party frame may have
 *  no storage, and then the page offers no switcher. */
export function canSwitch(): boolean {
  if (!viaTunnel()) return true;
  try {
    window.localStorage.setItem(`${TUNNEL_APP_KEY}.probe`, "1");
    window.localStorage.removeItem(`${TUNNEL_APP_KEY}.probe`);
    return true;
  } catch {
    return false;
  }
}

function webChoice(): string {
  try {
    const match = document.cookie.match(new RegExp(`(?:^|;\\s*)${WEB_APP_COOKIE}=([^;]*)`));
    const app = match ? decodeURIComponent(match[1]) : "";
    return APP_RE.test(app) ? app : MAIN_APP;
  } catch {
    return MAIN_APP;
  }
}

/** The app of this page (main outside the browser and without a choice). The
 *  Office AI tile build is always the office app: it shares its origin with the
 *  Matrix bootloader, so its stored room, scope and drafts must not mix. */
export function currentApp(): string {
  if (typeof window === "undefined") return MAIN_APP;
  if (viaTunnel()) return tunnelChoice();
  return __AIBOX_BOOT_APP__ === "office" ? "office" : webChoice();
}

/** A storage key of this app: the plain key for main, so nothing stored
 *  before the switcher existed is lost. */
export function appKey(base: string): string {
  const app = currentApp();
  return app === MAIN_APP ? base : `${base}@${app}`;
}

/** The tunnel prefix of the main app, where the gateway lists the apps. */
export function mainTunnelPrefix(): string | undefined {
  return tunnelPrefix();
}

/** The tunnel prefix of this page's app (undefined outside the tunnel). */
export function appTunnelPrefix(): string | undefined {
  const base = tunnelPrefix();
  if (!base) return undefined;
  const app = tunnelChoice();
  return app === MAIN_APP ? base : `${base}apps/${app}/`;
}

/** Switch to `app`: through the tunnel the choice is stored, behind the web
 *  front the front's own link sets its cookie. Either way the page reloads. */
export function switchApp(app: string): void {
  if (!APP_RE.test(app)) return;
  if (!viaTunnel()) {
    window.location.assign(`/_app/${app}`);
    return;
  }
  try {
    if (app === MAIN_APP) window.localStorage.removeItem(TUNNEL_APP_KEY);
    else window.localStorage.setItem(TUNNEL_APP_KEY, app);
  } catch {
    return;
  }
  window.location.reload();
}

/** A stored tunnel choice the gateway no longer offers goes back to main. */
function forgetTunnelChoice(): void {
  try {
    window.localStorage.removeItem(TUNNEL_APP_KEY);
  } catch {
    // Nothing stored.
  }
}

function asSwitch(apps: unknown, labels: unknown): AppSwitch {
  const list = Array.isArray(apps)
    ? apps.filter((a): a is string => typeof a === "string" && APP_RE.test(a))
    : [];
  const names: Record<string, string> = {};
  if (labels && typeof labels === "object") {
    for (const [app, label] of Object.entries(labels as Record<string, unknown>)) {
      if (APP_RE.test(app) && typeof label === "string" && label) names[app] = label;
    }
  }
  return { apps: list, labels: names };
}

/** The apps the user may switch to, or null (one app, no front, no storage).
 *  Through the tunnel a stored choice the gateway no longer offers (the user
 *  lost access) is dropped and the page reloads as main. */
export async function loadAppSwitch(): Promise<AppSwitch | null> {
  if (typeof window === "undefined") return null;
  const main = mainTunnelPrefix();
  if (!main) {
    const session = await fetchGateSession();
    if (!session.ok || !session.standalone || !session.authenticated) return null;
    return session.app_switch ? asSwitch(session.app_switch.apps, session.app_switch.labels) : null;
  }
  const fetcher = (globalThis as { frameSocketFetcher?: typeof fetch }).frameSocketFetcher;
  if (!fetcher) return null;
  let found: AppSwitch;
  try {
    const res = await fetcher(`${main}apps`, { signal: AbortSignal.timeout(8000) });
    if (!res.ok) return null;
    const body = (await res.json()) as { apps?: unknown; labels?: unknown };
    found = asSwitch(body.apps, body.labels);
  } catch {
    return null;
  }
  const app = tunnelChoice();
  if (app !== MAIN_APP && !found.apps.includes(app)) {
    forgetTunnelChoice();
    window.location.reload();
    return null;
  }
  return found.apps.length > 1 && canSwitch() ? found : null;
}

const DEFAULT_LABELS: Record<string, string> = { main: "Matrix AI", office: "Office AI" };

/** The name of an app in the switcher: the box's, else the UI's, else its id. */
export function appLabel(app: string, labels: Record<string, string>): string {
  return labels[app] || DEFAULT_LABELS[app] || app;
}
