// The app this page shows when a box runs more than one (P4: the Matrix AI as
// main, further instances such as the Office AI next to it).
//
// * Through the ViVeSecBox tunnel (the Matrix bootloader) the page asks the
//   tunnel gateway for `apps`; after a switch the calls go to
//   `<matrix prefix>apps/<id>/...` instead of `<matrix prefix>...`.
// * On the Office AI tile (its bootloader, no Matrix prefix) the page is the
//   paired Office AI adapter's. That adapter relays `/api/v1/ui/matrix/*` to the
//   same gateway (adapter/matrix_relay.py), so the other apps are reached there,
//   with a choice of its own (both tiles share one origin).
// * Behind the web front the `matrix_app` cookie picks the UI server, so the
//   page is the one of that app; switching is a link to `/_app/<id>`.
//
// The app is fixed for the life of the page: a switch reloads it. On a tile the
// switch is handed to that one reload only (session storage, per tile, short
// lived): every other start of a tile shows the tile's own app, so the app the
// user picked in the ViVeSec always wins over an earlier switch. The page keeps
// its room, scope, conversations and drafts per app (appKey).

import { fetchGateSession } from "@/lib/auth/client";
import {
  MAIN_APP,
  VIVEFLOW_APP,
  VIVEFLOW_OPEN_PATH,
  WEB_APP_COOKIE,
  type AppSwitch,
} from "@/lib/auth/protocol";
import { channelFetch, noteChannel } from "@/lib/rag/frame-channel";

const APP_RE = /^[a-z][a-z0-9-]{0,31}$/;
const TUNNEL_APP_KEY = "matrix_tunnel_app";
const OFFICE_APP = "office";
const OFFICE_TILE_KEY = "office_tile_app";
const OFFICE_RELAY_PREFIX = "/api/v1/ui/matrix/";
// How long a switch waits for its reload (the bootloader waits up to 30 s for
// the frame socket before it fetches the app).
const SWITCH_HANDOFF_MS = 120_000;

// The app of this page on a tile, read once.
let pageChoice: string | undefined;

function frameFetcher(): typeof fetch | undefined {
  return (globalThis as { frameSocketFetcher?: typeof fetch }).frameSocketFetcher;
}

/** The Office AI tile: its bootloader names no Matrix prefix. */
function onOfficeTile(): boolean {
  return (
    __AIBOX_BOOT_APP__ === OFFICE_APP &&
    Boolean(frameFetcher()) &&
    !(globalThis as { matrixApiPrefix?: string }).matrixApiPrefix
  );
}

/** Where the tunnel gateway answers: the Matrix prefix, or on the Office AI
 *  tile its adapter's relay. */
function tunnelPrefix(): string | undefined {
  if (!frameFetcher()) return undefined;
  if (onOfficeTile()) return OFFICE_RELAY_PREFIX;
  return (globalThis as { matrixApiPrefix?: string }).matrixApiPrefix || undefined;
}

/** True inside a ViVeSecBox bootloader, where the page keeps the choice. */
export function viaTunnel(): boolean {
  return Boolean(tunnelPrefix());
}

function choiceKey(): string {
  return onOfficeTile() ? OFFICE_TILE_KEY : TUNNEL_APP_KEY;
}

/** The app a tile opens without a choice: its own. */
function tileApp(): string {
  return onOfficeTile() ? OFFICE_APP : MAIN_APP;
}

function reloaded(): boolean {
  try {
    const entry = performance.getEntriesByType("navigation")[0] as
      | PerformanceNavigationTiming
      | undefined;
    return entry ? entry.type === "reload" : true;
  } catch {
    return true;
  }
}

/** The switch handed to this page by the reload of switchApp, taken once. */
function takeSwitch(): string | null {
  try {
    // Earlier releases kept the switch for good, so a tile kept opening the
    // other app: such a choice is dropped.
    window.localStorage.removeItem(TUNNEL_APP_KEY);
    window.localStorage.removeItem(OFFICE_TILE_KEY);
  } catch {
    // No storage: nothing kept.
  }
  try {
    const raw = window.sessionStorage.getItem(choiceKey());
    if (raw === null) return null;
    window.sessionStorage.removeItem(choiceKey());
    const handed = JSON.parse(raw) as { app?: unknown; at?: unknown } | null;
    const app = handed && typeof handed.app === "string" ? handed.app : "";
    const age = handed && typeof handed.at === "number" ? Date.now() - handed.at : -1;
    if (!APP_RE.test(app) || age < 0 || age > SWITCH_HANDOFF_MS) return null;
    // A new start of the tile (not the switch's reload) shows the tile's app.
    return reloaded() ? app : null;
  } catch {
    return null;
  }
}

function tunnelChoice(): string {
  if (pageChoice === undefined) pageChoice = takeSwitch() ?? tileApp();
  return pageChoice;
}

/** Whether a switch can last over the reload: a third-party frame may have
 *  no storage, and then the page offers no switcher. */
export function canSwitch(): boolean {
  if (!viaTunnel()) return true;
  try {
    window.sessionStorage.setItem(`${TUNNEL_APP_KEY}.probe`, "1");
    window.sessionStorage.removeItem(`${TUNNEL_APP_KEY}.probe`);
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
 *  Office AI build is the office app unless its tile chose another: it shares
 *  its origin with the Matrix bootloader, so its stored room, scope and drafts
 *  must not mix. */
export function currentApp(): string {
  if (typeof window === "undefined") return MAIN_APP;
  if (viaTunnel()) return tunnelChoice();
  return __AIBOX_BOOT_APP__ === OFFICE_APP ? OFFICE_APP : webChoice();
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

/** The tunnel prefix of this page's app; undefined outside the tunnel and on
 *  the Office AI tile showing its own app (its adapter's plain /api/v1/ui/). */
export function appTunnelPrefix(): string | undefined {
  const base = tunnelPrefix();
  if (!base) return undefined;
  const app = tunnelChoice();
  if (onOfficeTile() && app === OFFICE_APP) return undefined;
  return app === MAIN_APP ? base : `${base}apps/${app}/`;
}

/** Switch to `app`: through the tunnel the choice is handed to the reload,
 *  behind the web front the front's own link sets its cookie. Either way the
 *  page reloads. */
export function switchApp(app: string): void {
  if (!APP_RE.test(app)) return;
  if (!viaTunnel()) {
    window.location.assign(`/_app/${app}`);
    return;
  }
  if (!handOver(app)) return;
  noteChannel("switch", { detail: `${currentApp()} -> ${app}` });
  window.location.reload();
}

/** Hands `app` to the next reload of this tile; false without storage. */
function handOver(app: string): boolean {
  try {
    if (app === tileApp()) window.sessionStorage.removeItem(choiceKey());
    else window.sessionStorage.setItem(choiceKey(), JSON.stringify({ app, at: Date.now() }));
    return true;
  } catch {
    return false;
  }
}

/** Reloads the page showing the same app: on a tile the app chosen in the
 *  switcher is handed to the reload again, so a reload after a lost frame
 *  channel does not fall back to the tile's own app. */
export function reloadApp(): void {
  if (viaTunnel()) {
    handOver(currentApp());
    noteChannel("reload", { detail: currentApp() });
  }
  window.location.reload();
}

/** A tunnel choice the gateway no longer offers goes back to the tile's app:
 *  the reload has no switch handed to it. */
function forgetTunnelChoice(): void {
  try {
    window.sessionStorage.removeItem(choiceKey());
  } catch {
    // Nothing handed over.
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
 *  lost access) is dropped and the page reloads as the tile's app. The Office
 *  AI tile always offers its own app, so it never loses the way back. */
export async function loadAppSwitch(): Promise<AppSwitch | null> {
  if (typeof window === "undefined") return null;
  const main = mainTunnelPrefix();
  if (!main) {
    const session = await fetchGateSession();
    if (!session.ok || !session.standalone || !session.authenticated) return null;
    return session.app_switch ? asSwitch(session.app_switch.apps, session.app_switch.labels) : null;
  }
  const fetcher = frameFetcher();
  if (!fetcher) return null;
  const app = tunnelChoice();
  const office = onOfficeTile();
  const relayed = office && app !== OFFICE_APP;
  let found: AppSwitch;
  try {
    const res = await channelFetch(fetcher, `${main}apps`, { signal: AbortSignal.timeout(8000) });
    if (!res.ok) {
      // No relay (any more) or the gateway refuses this user: the tile's own app.
      if (relayed) {
        forgetTunnelChoice();
        window.location.reload();
      }
      return null;
    }
    const body = (await res.json()) as { apps?: unknown; labels?: unknown };
    found = asSwitch(body.apps, body.labels);
  } catch {
    if (!relayed || !canSwitch()) return null;
    return { apps: [app, OFFICE_APP], labels: {} };
  }
  if (office && !found.apps.includes(OFFICE_APP)) found.apps.push(OFFICE_APP);
  if (app !== tileApp() && !found.apps.includes(app)) {
    forgetTunnelChoice();
    window.location.reload();
    return null;
  }
  return found.apps.length > 1 && canSwitch() ? found : null;
}

/** ViveFlow behind the web front: a tab of its own, so this page stays as it is. */
export function openViveflowTab(): void {
  window.open(VIVEFLOW_OPEN_PATH, "_blank", "noopener");
}

/** Where the tunnel gateway answers for ViveFlow; undefined behind the web front. */
export function viveflowPrefix(): string | undefined {
  const base = tunnelPrefix();
  return base ? `${base}apps/${VIVEFLOW_APP}/` : undefined;
}

const DEFAULT_LABELS: Record<string, string> = {
  main: "Matrix AI",
  office: "Office AI",
  [VIVEFLOW_APP]: "ViveFlow",
};

/** The name of an app in the switcher: the box's, else the UI's, else its id. */
export function appLabel(app: string, labels: Record<string, string>): string {
  return labels[app] || DEFAULT_LABELS[app] || app;
}
