// Login gate of the box-hosted web UI in standalone mode (E27 S4).
//
// With ADAPTER_INTEGRATION=standalone there is no ViVeSecBox in front of the
// box to vouch for its users, so this server does it: it signs users in against
// the authentication service (auth_service/, loopback only, service key), keeps
// the session secret in an HttpOnly cookie, and relays every /api/v1 call to the
// adapter with a short-lived signed identity token (VVS-Identity) instead of the
// demo identity. The adapter verifies the token (ADAPTER_IDENTITY_MODE=require).
//
//   Browser ──HTTPS──▶ nginx ──▶ this gate ──service key──▶ auth_service
//                                   │
//                                   └──VVS-Identity (JWT)──▶ adapter
//
// Guarantees:
//   * Every /api/v1 call needs a session; the identity headers come only from
//     the token, never from the browser. VVS-Drive is one of the token's rooms
//     (the adapter always searches the active drive, so it must be granted).
//   * State-changing calls need the double-submit CSRF token and a same-origin
//     Origin / Sec-Fetch-Site; the cookies are __Host-, Secure, SameSite=Strict.
//   * Unknown ADAPTER_INTEGRATION values keep the gate on (fail closed).
//
// Paired box (P3): with ADAPTER_INTEGRATION=vivesecbox the gate is off (the
// ViVeSecBox embeds the UI and vouches for its users) unless AUTH_GATE=on. Then
// this server is the box's own web channel: local accounts sign in here, the
// adapter takes them for local users (never ViVeSecBox users) and decides their
// drives itself, which the room picker asks from it (/api/v1/ui/rooms). A
// signed-in account can link itself to its ViVeSecBox user with a short code.
//
// Every call to the authentication service names the app this UI serves
// (AUTH_APP, default main): an account without access to it gets a no-access
// page, and its tokens are only valid at that app's adapter.
//
// Env (server-only): ADAPTER_INTEGRATION, AUTH_GATE, AUTH_APP, AUTH_URL
// (loopback, default http://127.0.0.1:8097), AUTH_SERVICE_KEY_FILE (default
// /data/auth/service.key), ADAPTER_IDENTITY_HEADER (default VVS-Identity),
// ADAPTER_DRIVE_PREFIX.

import { Buffer } from "node:buffer";
import { createHash, randomBytes, timingSafeEqual } from "node:crypto";
import { readFileSync } from "node:fs";
import process from "node:process";

import { adapterGet, encodeVvsDrive, isRelayed, relayToAdapter } from "../rag/adapter-proxy.server";
import {
  ADMIN_PATH,
  ADMIN_ROLE,
  AUTH_SIGNAL_HEADER,
  CSRF_COOKIE,
  CSRF_HEADER,
  LOGIN_COOKIE,
  LOGIN_PATH,
  NO_ACCESS_PATH,
  PASSWORD_PATH,
  SESSION_COOKIE,
  WEB_APPS_HEADER,
  type AppSwitch,
  type GateUser,
} from "./protocol";
import { qrModules } from "./qr.server";

const AUTH_TIMEOUT_MS = 20_000; // scrypt waits for a free slot under load
const MAX_AUTH_BODY = 8 * 1024;
// The group map of the directory is the largest administrative request.
const MAX_ADMIN_BODY = 64 * 1024;
const TOKEN_REFRESH_MARGIN_S = 30;
const MAX_CACHED_TOKENS = 1000;
// How long the room picker of a paired box keeps the adapter's answer; the
// adapter checks the drive again on every call either way.
const ROOMS_CACHE_S = 30;
const SECRET_RE = /^[A-Za-z0-9_-]{20,128}$/;
const APP_RE = /^[a-z][a-z0-9-]{0,31}$/;

// Served without a session: the login page needs its own scripts and styles.
// Only plain file names qualify: the app router decodes and normalises paths
// itself, so anything it could read differently goes through the session check.
const PUBLIC_ASSET_RE = /^\/(?:assets|icons)(?:\/[A-Za-z0-9_-][A-Za-z0-9._-]*)+$/;
const PUBLIC_EXACT = new Set([
  "/favicon.ico",
  "/manifest.webmanifest",
  "/sw.js",
  "/offline.html",
  "/robots.txt",
]);
// Percent-encoded control characters, dots, slashes and backslashes: the router
// strips or resolves them after this gate looked at the path (e.g.
// /assets/.%01./_serverFn/x becomes /_serverFn/x), so no app path may carry them.
const AMBIGUOUS_PATH_RE = /%(?:[01][0-9a-f]|7f|2e|2f|5c)/i;

type Mode = "vivesecbox" | "standalone";

const warned = new Set<string>();
function warnOnce(message: string) {
  if (warned.has(message)) return;
  warned.add(message);
  console.warn(`[gate] ${message}`);
}

export function integrationMode(): Mode {
  const raw = (process.env.ADAPTER_INTEGRATION ?? "").trim().toLowerCase();
  if (!raw || raw === "vivesecbox") return "vivesecbox";
  if (raw !== "standalone") {
    warnOnce(`unknown ADAPTER_INTEGRATION=${JSON.stringify(raw)}: login gate stays on`);
  }
  return "standalone";
}

type GateMode = "off" | "standalone" | "paired";

/** Whether the gate is on, and for which kind of box. A paired box needs
 *  AUTH_GATE=on; any other value than "off" keeps it on there (fail closed). */
export function gateMode(): GateMode {
  if (integrationMode() === "standalone") return "standalone";
  const raw = (process.env.AUTH_GATE ?? "").trim().toLowerCase();
  if (!raw || raw === "off") return "off";
  if (raw !== "on") warnOnce(`unknown AUTH_GATE=${JSON.stringify(raw)}: login gate stays on`);
  return "paired";
}

/** The app this UI serves at the authentication service; null (nobody signs
 *  in) when AUTH_APP is not a valid app name. */
function authApp(): string | null {
  const raw = (process.env.AUTH_APP ?? "").trim().toLowerCase() || "main";
  if (APP_RE.test(raw)) return raw;
  warnOnce(`AUTH_APP=${JSON.stringify(raw)} is not an app name; nobody can sign in`);
  return null;
}

// ---------------------------------------------------------------- responses

function noStore(headers?: Headers): Headers {
  const out = headers ?? new Headers();
  out.set("cache-control", "no-store");
  return out;
}

function json(body: unknown, status = 200, headers?: Headers): Response {
  const out = noStore(headers);
  out.set("content-type", "application/json; charset=utf-8");
  return new Response(JSON.stringify(body), { status, headers: out });
}

function redirect(location: string, headers?: Headers): Response {
  const out = noStore(headers);
  out.set("location", location);
  return new Response(null, { status: 302, headers: out });
}

type CookieOptions = { httpOnly: boolean; maxAge?: number };

function cookie(name: string, value: string, options: CookieOptions): string {
  const parts = [`${name}=${value}`, "Path=/", "Secure", "SameSite=Strict"];
  if (options.httpOnly) parts.push("HttpOnly");
  if (options.maxAge !== undefined)
    parts.push(`Max-Age=${Math.max(0, Math.floor(options.maxAge))}`);
  return parts.join("; ");
}

function clearCookie(name: string, httpOnly = true): string {
  return cookie(name, "", { httpOnly, maxAge: 0 });
}

function readCookies(request: Request): Map<string, string> {
  const jar = new Map<string, string>();
  for (const part of (request.headers.get("cookie") ?? "").split(";")) {
    const at = part.indexOf("=");
    if (at <= 0) continue;
    const name = part.slice(0, at).trim();
    // The first value wins, as browsers send the most specific cookie first.
    if (!jar.has(name)) jar.set(name, part.slice(at + 1).trim());
  }
  return jar;
}

function secretCookie(request: Request, name: string): string | null {
  const value = readCookies(request).get(name) ?? "";
  return SECRET_RE.test(value) ? value : null;
}

const newCsrfToken = () => randomBytes(32).toString("base64url");

// ---------------------------------------------------------------- request facts

function isLoopbackAddress(address: string): boolean {
  const a = address
    .trim()
    .toLowerCase()
    .replace(/^::ffff:/, "");
  return a === "::1" || a.startsWith("127.");
}

/**
 * The browser's address for the per-client throttle and the event log. Only a
 * loopback peer (nginx, or the Tailscale relay on the box) is trusted to report
 * it: both write X-Forwarded-For so that its last entry is the address they saw.
 */
export function clientAddress(request: Request): string {
  const peer = String((request as { ip?: unknown }).ip ?? "");
  let address = peer;
  if (peer && isLoopbackAddress(peer)) {
    const forwarded = (request.headers.get("x-forwarded-for") ?? "").split(",");
    const last = forwarded[forwarded.length - 1]?.trim();
    if (last) address = last;
  }
  return address.replace(/^::ffff:/i, "").slice(0, 64);
}

function sameOrigin(request: Request): boolean {
  const site = request.headers.get("sec-fetch-site");
  if (site && site !== "same-origin") return false;
  const origin = request.headers.get("origin");
  if (origin === null) return true;
  const host = (request.headers.get("host") ?? "").toLowerCase();
  try {
    return Boolean(host) && new URL(origin).host.toLowerCase() === host;
  } catch {
    return false;
  }
}

function csrfValid(request: Request): boolean {
  if (!sameOrigin(request)) return false;
  const expected = Buffer.from(readCookies(request).get(CSRF_COOKIE) ?? "");
  const presented = Buffer.from(request.headers.get(CSRF_HEADER) ?? "");
  if (expected.length < 32 || presented.length !== expected.length) return false;
  return timingSafeEqual(presented, expected);
}

const isSafeMethod = (method: string) => method === "GET" || method === "HEAD";

// ---------------------------------------------------------------- auth service

type AuthReply = { status: number; data: Record<string, unknown> };

let serviceKey: string | null = null;

function authBase(): string | null {
  const raw = (process.env.AUTH_URL ?? "http://127.0.0.1:8097").trim().replace(/\/+$/, "");
  try {
    const url = new URL(raw);
    const host = url.hostname.replace(/^\[|\]$/g, "").toLowerCase();
    if (url.protocol === "http:" && (host === "localhost" || isLoopbackAddress(host))) return raw;
  } catch {
    // reported below
  }
  warnOnce(`AUTH_URL=${JSON.stringify(raw)} is not a loopback http:// URL; nobody can sign in`);
  return null;
}

function readServiceKey(): string | null {
  if (serviceKey) return serviceKey;
  const path = (process.env.AUTH_SERVICE_KEY_FILE ?? "/data/auth/service.key").trim();
  try {
    const key = readFileSync(path, "utf-8").trim();
    if (key.length >= 32) {
      serviceKey = key;
      return key;
    }
    warnOnce(`AUTH_SERVICE_KEY_FILE ${path} is too short`);
  } catch {
    warnOnce(`AUTH_SERVICE_KEY_FILE ${path} is not readable`);
  }
  return null;
}

async function authCall(path: string, body: Record<string, unknown>): Promise<AuthReply> {
  const base = authBase();
  const key = readServiceKey();
  if (!base || !key) return { status: 503, data: { ok: false, error: "auth_unavailable" } };
  try {
    const res = await fetch(`${base}${path}`, {
      method: "POST",
      headers: { "content-type": "application/json", "X-Auth-Service-Key": key },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(AUTH_TIMEOUT_MS),
    });
    let data: Record<string, unknown> = {};
    try {
      data = (await res.json()) as Record<string, unknown>;
    } catch {
      data = {};
    }
    if (res.status === 401 && data.error === "service_key") {
      // The key file may have been replaced; read it again next time.
      serviceKey = null;
      console.error("[gate] the authentication service refused the service key");
      return { status: 503, data: { ok: false, error: "auth_unavailable" } };
    }
    if (res.status >= 500) return { status: 503, data: { ok: false, error: "auth_unavailable" } };
    return { status: res.status, data };
  } catch (err) {
    console.error(`[gate] authentication service unreachable: ${(err as Error).message}`);
    return { status: 503, data: { ok: false, error: "auth_unavailable" } };
  }
}

function errorCode(reply: AuthReply): string {
  return typeof reply.data.error === "string" ? reply.data.error : "auth_failed";
}

/** A call about this UI's app: the app goes with it, or nobody gets in. */
async function appCall(path: string, body: Record<string, unknown>): Promise<AuthReply> {
  const app = authApp();
  if (!app) return { status: 503, data: { ok: false, error: "auth_unavailable" } };
  return authCall(path, { ...body, app });
}

function asUser(raw: unknown): GateUser | null {
  if (!raw || typeof raw !== "object") return null;
  const u = raw as Record<string, unknown>;
  if (typeof u.username !== "string" || !u.username) return null;
  const list = (v: unknown) =>
    Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : [];
  return {
    username: u.username,
    display_name: typeof u.display_name === "string" ? u.display_name : "",
    source: u.source === "ldap" ? "ldap" : "local",
    roles: list(u.roles),
    drives: list(u.drives),
  };
}

// ---------------------------------------------------------------- tokens

type CachedToken = {
  token: string;
  expiresAt: number;
  user: GateUser;
  /** The ViVeSecBox user the token links to (paired app), from its claims. */
  vvsUser: string | null;
  /** The adapter's room list for the picker of a paired box, and its time. */
  rooms?: { drives: string[]; at: number };
};
const tokens = new Map<string, CachedToken>();

const cacheKey = (secret: string) => createHash("sha256").update(secret).digest("hex");

function forgetSession(secret: string | null) {
  if (secret) tokens.delete(cacheKey(secret));
}

/** The `vvs_user` claim of a token the authentication service just issued. */
function linkedUserOf(token: string): string | null {
  try {
    const claims = JSON.parse(
      Buffer.from(token.split(".")[1] ?? "", "base64url").toString("utf-8"),
    ) as Record<string, unknown>;
    return typeof claims.vvs_user === "string" && claims.vvs_user ? claims.vvs_user : null;
  } catch {
    return null;
  }
}

/** Drop the cached tokens of the users an administrator just changed, so a
 *  new role, room or suspension applies at the next request instead of when
 *  the cached token expires. */
function forgetUsers(match: (user: GateUser) => boolean) {
  for (const [key, cached] of tokens) {
    if (match(cached.user)) tokens.delete(key);
  }
}

type TokenResult =
  | { ok: true; token: string; user: GateUser; cached: CachedToken }
  | { ok: false; reason: "login" | "password" | "no_access" | "unavailable" };

async function identityToken(secret: string): Promise<TokenResult> {
  const key = cacheKey(secret);
  const now = Date.now() / 1000;
  const cached = tokens.get(key);
  if (cached && cached.expiresAt - now > TOKEN_REFRESH_MARGIN_S) {
    return { ok: true, token: cached.token, user: cached.user, cached };
  }
  tokens.delete(key);
  const reply = await appCall("/auth/token", { session: secret });
  const user = asUser(reply.data.user);
  if (reply.status === 200 && typeof reply.data.token === "string" && user) {
    const expiresAt = Number(reply.data.expires_at) || now;
    if (tokens.size >= MAX_CACHED_TOKENS) {
      const oldest = tokens.keys().next().value;
      if (oldest !== undefined) tokens.delete(oldest);
    }
    const entry: CachedToken = {
      token: reply.data.token,
      expiresAt,
      user,
      vvsUser: linkedUserOf(reply.data.token),
    };
    tokens.set(key, entry);
    return { ok: true, token: entry.token, user, cached: entry };
  }
  if (reply.status === 403 && reply.data.error === "password_change_required") {
    return { ok: false, reason: "password" };
  }
  if (reply.status === 403 && reply.data.error === "app_forbidden") {
    return { ok: false, reason: "no_access" };
  }
  if (reply.status === 401) return { ok: false, reason: "login" };
  return { ok: false, reason: "unavailable" };
}

type SessionState =
  | { state: "none" }
  | { state: "unavailable" }
  | {
      state: "active";
      secret: string;
      user: GateUser;
      member: boolean;
      /** The configured apps the account belongs to, main first. */
      apps: string[];
      vvsLink: string | null;
      passwordChangeRequired: boolean;
      passwordMinLength: number;
    };

async function currentSession(request: Request): Promise<SessionState> {
  const secret = secretCookie(request, SESSION_COOKIE);
  if (!secret) return { state: "none" };
  const reply = await appCall("/auth/me", { session: secret });
  const user = asUser(reply.data.user);
  if (reply.status === 200 && user) {
    const vvsLink =
      typeof reply.data.vvs_link === "string" && reply.data.vvs_link ? reply.data.vvs_link : null;
    // A link made or removed since the cached token was issued: the next call
    // gets a fresh token, so the new drives apply (or end) right away.
    const cached = tokens.get(cacheKey(secret));
    if (cached && cached.vvsUser !== vvsLink) forgetSession(secret);
    return {
      state: "active",
      secret,
      user,
      member: reply.data.member !== false,
      apps: Array.isArray(reply.data.apps)
        ? reply.data.apps.filter((a): a is string => typeof a === "string" && APP_RE.test(a))
        : [],
      vvsLink,
      passwordChangeRequired: reply.data.password_change_required === true,
      passwordMinLength: Number(reply.data.password_min_length) || 12,
    };
  }
  if (reply.status === 401) {
    forgetSession(secret);
    return { state: "none" };
  }
  return { state: "unavailable" };
}

// ---------------------------------------------------------------- rooms

const normDrive = (path: string) => path.replace(/\/+$/, "");

/** The active drive: the browser's choice when the token grants it, else the first room. */
export function activeDrive(granted: string[], hint: string | null): string | null {
  if (hint) {
    const wanted = normDrive(hint.trim());
    const match = granted.find((d) => normDrive(d) === wanted);
    if (match) return match;
  }
  return granted[0] ?? null;
}

const withSlash = (path: string) => `${normDrive(path)}/`;

// ---------------------------------------------------------------- handlers

/** The body as JSON, or null when it is larger than `limit` or not an object.
 *  Read in chunks, so an oversized body is dropped before it is held in memory. */
async function readJson(
  request: Request,
  limit = MAX_AUTH_BODY,
): Promise<Record<string, unknown> | null> {
  const declared = Number(request.headers.get("content-length") ?? "0");
  if (declared > limit) return null;
  const reader = request.body?.getReader();
  const chunks: Uint8Array[] = [];
  let size = 0;
  if (reader) {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > limit) {
        await reader.cancel().catch(() => undefined);
        return null;
      }
      chunks.push(value);
    }
  }
  try {
    const parsed = JSON.parse(Buffer.concat(chunks).toString("utf-8")) as unknown;
    return parsed && typeof parsed === "object" && !Array.isArray(parsed)
      ? (parsed as Record<string, unknown>)
      : null;
  } catch {
    return null;
  }
}

const str = (v: unknown, max: number) => (typeof v === "string" && v.length <= max ? v : "");

function issuerOf(uri: string): string {
  try {
    return new URL(uri).searchParams.get("issuer") ?? "";
  } catch {
    return "";
  }
}

// ---------------------------------------------------------------- app switcher

/** MATRIX_APP_LABELS (`id=name,...`): the names of the apps in the switcher.
 *  Lenient: an entry that is not `app=name` is skipped. */
export function appLabels(raw = process.env.MATRIX_APP_LABELS ?? ""): Record<string, string> {
  const labels: Record<string, string> = {};
  for (const entry of raw.split(",")) {
    const at = entry.indexOf("=");
    if (at < 0) continue;
    const app = entry.slice(0, at).trim();
    const label = entry
      .slice(at + 1)
      .replace(/\s+/g, " ")
      .trim();
    if (APP_RE.test(app) && label && label.length <= 40 && !(app in labels)) labels[app] = label;
  }
  return labels;
}

/** The apps the user may switch to on the web front: the ones it serves (its
 *  header; none without the front) the account is a member of, in the front's
 *  order. Null when there is nothing to switch between. */
export function webAppSwitch(
  frontApps: string | null,
  memberOf: string[],
  labels: Record<string, string> = appLabels(),
): AppSwitch | null {
  const served = (frontApps ?? "")
    .split(",")
    .map((a) => a.trim())
    .filter((a) => APP_RE.test(a));
  const apps = [...new Set(served)].filter((a) => memberOf.includes(a));
  return apps.length > 1 ? { apps, labels } : null;
}

async function sessionInfo(request: Request): Promise<Response> {
  const headers = new Headers();
  if ((readCookies(request).get(CSRF_COOKIE) ?? "").length < 32) {
    headers.append("set-cookie", cookie(CSRF_COOKIE, newCsrfToken(), { httpOnly: false }));
  }
  const session = await currentSession(request);
  if (session.state === "unavailable") {
    return json({ ok: false, error: "auth_unavailable" }, 503, headers);
  }
  const gate = { app: authApp() ?? "", paired: gateMode() === "paired" };
  if (session.state === "none") {
    if (readCookies(request).has(SESSION_COOKIE)) {
      headers.append("set-cookie", clearCookie(SESSION_COOKIE));
    }
    return json({ ok: true, standalone: true, ...gate, authenticated: false }, 200, headers);
  }
  return json(
    {
      ok: true,
      standalone: true,
      ...gate,
      authenticated: true,
      user: session.user,
      member: session.member,
      vvs_link: session.vvsLink,
      password_change_required: session.passwordChangeRequired,
      password_min_length: session.passwordMinLength,
      app_switch: webAppSwitch(request.headers.get(WEB_APPS_HEADER), session.apps),
    },
    200,
    headers,
  );
}

async function login(request: Request, body: Record<string, unknown>): Promise<Response> {
  const username = str(body.username, 256).trim().toLowerCase();
  const reply = await authCall("/auth/login", {
    username,
    password: str(body.password, 4096),
    client: clientAddress(request),
  });
  if (
    reply.status !== 200 ||
    typeof reply.data.challenge !== "string" ||
    !SECRET_RE.test(reply.data.challenge)
  ) {
    return json({ ok: false, error: errorCode(reply) }, reply.status === 200 ? 502 : reply.status);
  }
  const headers = new Headers();
  const maxAge = Number(reply.data.expires_in) || 300;
  headers.append(
    "set-cookie",
    cookie(LOGIN_COOKIE, reply.data.challenge, { httpOnly: true, maxAge }),
  );
  if (reply.data.step === "enroll") {
    const secret = str(reply.data.totp_secret, 128);
    const uri = str(reply.data.otpauth_uri, 1024);
    if (!secret || !uri) return json({ ok: false, error: "auth_failed" }, 502);
    return json(
      {
        ok: true,
        step: "enroll",
        secret,
        account: username,
        issuer: issuerOf(uri),
        qr: qrModules(uri),
      },
      200,
      headers,
    );
  }
  return json({ ok: true, step: "totp" }, 200, headers);
}

async function loginCode(request: Request, body: Record<string, unknown>): Promise<Response> {
  const challenge = secretCookie(request, LOGIN_COOKIE);
  if (!challenge) return json({ ok: false, error: "challenge_expired" }, 401);
  const reply = await authCall("/auth/login/totp", {
    challenge,
    code: str(body.code, 32),
    client: clientAddress(request),
  });
  const headers = new Headers();
  if (
    reply.status === 200 &&
    typeof reply.data.session === "string" &&
    SECRET_RE.test(reply.data.session)
  ) {
    // A session this browser held before is ended, not just forgotten.
    const previous = secretCookie(request, SESSION_COOKIE);
    if (previous) {
      forgetSession(previous);
      await authCall("/auth/logout", { session: previous, client: clientAddress(request) });
    }
    headers.append("set-cookie", clearCookie(LOGIN_COOKIE));
    headers.append("set-cookie", cookie(SESSION_COOKIE, reply.data.session, { httpOnly: true }));
    // A fresh CSRF token per session, so a value planted before the login is useless.
    headers.append("set-cookie", cookie(CSRF_COOKIE, newCsrfToken(), { httpOnly: false }));
    return json(
      { ok: true, password_change_required: reply.data.password_change_required === true },
      200,
      headers,
    );
  }
  const error = errorCode(reply);
  // A wrong code leaves the challenge usable (the service counts the attempts);
  // anything else ends it and the user starts again with the password.
  if (error !== "invalid_code" && error !== "too_many_attempts") {
    headers.append("set-cookie", clearCookie(LOGIN_COOKIE));
  }
  return json({ ok: false, error }, reply.status === 200 ? 502 : reply.status, headers);
}

async function changePassword(request: Request, body: Record<string, unknown>): Promise<Response> {
  const secret = secretCookie(request, SESSION_COOKIE);
  if (!secret) return loginRequired();
  const reply = await authCall("/auth/password", {
    session: secret,
    current_password: str(body.current_password, 4096),
    new_password: str(body.new_password, 4096),
    client: clientAddress(request),
  });
  forgetSession(secret);
  if (reply.status === 200) return json({ ok: true });
  if (reply.status === 401) return loginRequired();
  return json({ ok: false, error: errorCode(reply) }, reply.status);
}

async function logout(request: Request): Promise<Response> {
  const secret = secretCookie(request, SESSION_COOKIE);
  forgetSession(secret);
  if (secret) await authCall("/auth/logout", { session: secret, client: clientAddress(request) });
  const headers = new Headers();
  headers.append("set-cookie", clearCookie(SESSION_COOKIE));
  headers.append("set-cookie", clearCookie(LOGIN_COOKIE));
  headers.append("set-cookie", cookie(CSRF_COOKIE, newCsrfToken(), { httpOnly: false }));
  return json({ ok: true }, 200, headers);
}

function loginRequired(): Response {
  const headers = new Headers();
  headers.set(AUTH_SIGNAL_HEADER, "login");
  headers.append("set-cookie", clearCookie(SESSION_COOKIE));
  return json({ ok: false, error: "login_required" }, 401, headers);
}

function passwordRequired(): Response {
  const headers = new Headers();
  headers.set(AUTH_SIGNAL_HEADER, "password");
  return json({ ok: false, error: "password_change_required" }, 403, headers);
}

function noAccess(): Response {
  const headers = new Headers();
  headers.set(AUTH_SIGNAL_HEADER, "no_access");
  return json({ ok: false, error: "app_forbidden" }, 403, headers);
}

/** Linking the signed-in account to its ViVeSecBox user (P3, paired box only).
 *  `start` makes a short code the ViVeSecBox user types in the AI opened from
 *  the ViVeSecBox; `remove` ends the link. The drives follow at the next call. */
async function linkCall(request: Request, action: "start" | "remove"): Promise<Response> {
  const secret = secretCookie(request, SESSION_COOKIE);
  if (!secret) return loginRequired();
  const reply = await appCall(`/auth/link/${action}`, {
    session: secret,
    client: clientAddress(request),
  });
  if (action === "remove") forgetSession(secret);
  if (reply.status === 401) {
    forgetSession(secret);
    return loginRequired();
  }
  if (reply.status === 403 && reply.data.error === "password_change_required") {
    return passwordRequired();
  }
  if (reply.status === 403 && reply.data.error === "app_forbidden") return noAccess();
  if (reply.status !== 200) return json({ ok: false, error: errorCode(reply) }, reply.status);
  if (action === "remove") return json({ ok: true });
  const code = str(reply.data.code, 32);
  if (!code) return json({ ok: false, error: "auth_failed" }, 502);
  return json({ ok: true, code, expires_at: Number(reply.data.expires_at) || 0 });
}

// Administration (E27 S7): what the admin page may ask the authentication
// service. The service checks the admin role itself; the gate only adds the
// session and the client address, which the browser can never set.
const ADMIN_ACTIONS = new Set([
  "users",
  "users/create",
  "users/update",
  "users/delete",
  "users/reset-totp",
  "users/unlock",
  "users/reset-password",
  "users/unlink",
  "events",
  "system",
  "directory",
  "directory/map",
  "directory/check",
]);

async function adminCall(request: Request, action: string): Promise<Response> {
  if (!ADMIN_ACTIONS.has(action)) return json({ ok: false, error: "not_found" }, 404);
  if (request.method !== "POST") return json({ ok: false, error: "method_not_allowed" }, 405);
  if (!csrfValid(request)) return json({ ok: false, error: "csrf" }, 403);
  const secret = secretCookie(request, SESSION_COOKIE);
  if (!secret) return loginRequired();
  const body = await readJson(request, MAX_ADMIN_BODY);
  if (!body) return json({ ok: false, error: "bad_request" }, 400);
  const reply = await appCall(`/auth/admin/${action}`, {
    ...body,
    session: secret,
    client: clientAddress(request),
  });
  if (reply.status === 401) {
    forgetSession(secret);
    return loginRequired();
  }
  if (reply.status === 403 && reply.data.error === "password_change_required") {
    return passwordRequired();
  }
  if (reply.status === 200) {
    if (action.startsWith("users/") && typeof body.username === "string") {
      const target = body.username.trim().toLowerCase();
      forgetUsers((user) => user.username === target);
    } else if (action === "directory/map") {
      forgetUsers((user) => user.source === "ldap");
    }
  }
  return json(reply.data, reply.status);
}

const VIVEFLOW_REFUSED: Record<string, Record<string, string>> = {
  viveflow_forbidden: {
    en: "Your account may not use ViveFlow. Ask an administrator for the “viveflow” role.",
    hu: "A fiókod nem használhatja a ViveFlow-t. Kérd egy rendszergazdától a „viveflow” szerepkört.",
    da: "Din konto må ikke bruge ViveFlow. Bed en administrator om rollen “viveflow”.",
    de: "Ihr Konto darf ViveFlow nicht verwenden. Bitten Sie einen Administrator um die Rolle „viveflow“.",
  },
  viveflow_license: {
    en: "ViveFlow's licence has no free user left. Tell an administrator.",
    hu: "A ViveFlow licencében nincs több szabad felhasználó. Szólj egy rendszergazdának.",
    da: "ViveFlow-licensen har ingen ledige brugere. Sig det til en administrator.",
    de: "Die ViveFlow-Lizenz hat keinen freien Benutzer mehr. Informieren Sie einen Administrator.",
  },
  viveflow_unavailable: {
    en: "ViveFlow does not answer now. Try again in a minute.",
    hu: "A ViveFlow most nem válaszol. Próbáld újra egy perc múlva.",
    da: "ViveFlow svarer ikke lige nu. Prøv igen om et minut.",
    de: "ViveFlow antwortet gerade nicht. Versuchen Sie es in einer Minute erneut.",
  },
};

/** Opens ViveFlow in the browser tab that asked: a one-time code for the signed-in
 *  account, then its own HTTPS port on the same host. A link of another site carries
 *  no session cookie (SameSite=Strict) and ends at the login page. */
async function openViveflow(request: Request): Promise<Response> {
  const secret = secretCookie(request, SESSION_COOKIE);
  if (!secret) return redirect(LOGIN_PATH);
  const reply = await authCall("/auth/viveflow/launch", {
    session: secret,
    client: clientAddress(request),
  });
  if (reply.status === 401) return redirect(LOGIN_PATH);
  if (reply.data.error === "password_change_required") return redirect(PASSWORD_PATH);
  const path = str(reply.data.path, 512);
  const port = Number(reply.data.port) || 0;
  let host = "";
  try {
    host = new URL(`https://${request.headers.get("host") ?? ""}`).hostname;
  } catch {
    // refused below
  }
  if (reply.status === 200 && host && port && /^\/integration\/launch\?code=[\w-]+$/.test(path)) {
    const headers = new Headers({ "referrer-policy": "no-referrer" });
    return redirect(`https://${host}:${port}${path}`, headers);
  }
  const texts = VIVEFLOW_REFUSED[errorCode(reply)] ?? VIVEFLOW_REFUSED.viveflow_unavailable;
  const wanted = (request.headers.get("accept-language") ?? "").slice(0, 2).toLowerCase();
  return new Response(texts[wanted] ?? texts.en, {
    status: reply.status === 403 ? 403 : 503,
    headers: noStore(new Headers({ "content-type": "text/plain; charset=utf-8" })),
  });
}

async function handleAuthEndpoint(request: Request, path: string): Promise<Response> {
  if (path === "/auth/viveflow/open") {
    return request.method === "GET"
      ? openViveflow(request)
      : json({ ok: false, error: "method_not_allowed" }, 405);
  }
  if (path === "/auth/session") {
    return isSafeMethod(request.method)
      ? sessionInfo(request)
      : json({ ok: false, error: "method_not_allowed" }, 405);
  }
  if (path.startsWith("/auth/admin/")) return adminCall(request, path.slice("/auth/admin/".length));
  const actions: Record<string, (r: Request, b: Record<string, unknown>) => Promise<Response>> = {
    "/auth/login": login,
    "/auth/login/totp": loginCode,
    "/auth/password": changePassword,
    "/auth/logout": (r) => logout(r),
  };
  if (gateMode() === "paired") {
    actions["/auth/link/start"] = (r) => linkCall(r, "start");
    actions["/auth/link/remove"] = (r) => linkCall(r, "remove");
  }
  const action = actions[path];
  if (!action) return json({ ok: false, error: "not_found" }, 404);
  if (request.method !== "POST") return json({ ok: false, error: "method_not_allowed" }, 405);
  if (!csrfValid(request)) return json({ ok: false, error: "csrf" }, 403);
  const body = await readJson(request);
  if (!body) return json({ ok: false, error: "bad_request" }, 400);
  return action(request, body);
}

function identityHeaderName(): string {
  return (process.env.ADAPTER_IDENTITY_HEADER ?? "").trim() || "VVS-Identity";
}

/** The drives the signed-in account may open. A standalone box: its token's
 *  rooms. A paired box: the adapter's answer (its local rooms and, when linked,
 *  its ViVeSecBox user's drives), kept briefly; on failure none. */
async function roomsOf(identity: { token: string; user: GateUser; cached: CachedToken }) {
  if (gateMode() !== "paired") return identity.user.drives;
  const now = Date.now() / 1000;
  const held = identity.cached.rooms;
  if (held && now - held.at < ROOMS_CACHE_S) return held.drives;
  const reply = await adapterGet("/api/v1/ui/rooms", {
    [identityHeaderName()]: identity.token,
    "VVS-User": identity.user.username,
  });
  const drives =
    reply.status === 200 && Array.isArray(reply.data.drives)
      ? reply.data.drives.filter((d): d is string => typeof d === "string" && d.startsWith("/"))
      : [];
  if (reply.status === 200) identity.cached.rooms = { drives, at: now };
  else console.error(`[gate] the adapter did not list the rooms: HTTP ${reply.status}`);
  return drives;
}

async function handleApi(request: Request, url: URL): Promise<Response> {
  if (!isSafeMethod(request.method) && !csrfValid(request)) {
    return json({ ok: false, error: "csrf" }, 403);
  }
  const secret = secretCookie(request, SESSION_COOKIE);
  if (!secret) return loginRequired();
  const identity = await identityToken(secret);
  if (!identity.ok) {
    if (identity.reason === "login") return loginRequired();
    if (identity.reason === "password") return passwordRequired();
    if (identity.reason === "no_access") return noAccess();
    return json({ ok: false, error: "auth_unavailable" }, 503);
  }
  const rooms = await roomsOf(identity);
  const drive = activeDrive(rooms, request.headers.get("X-Demo-Drive"));
  const pathname = url.pathname.replace(/\/+$/, "");
  if (pathname === "/api/v1/ui/demo-config") {
    // The room picker of the gated UI: the rooms come from the token or the
    // adapter, never from the drive listing of the box.
    const driveRoot = process.env.ADAPTER_DRIVE_PREFIX ?? "/storage/drives";
    return json({
      drive: drive ? withSlash(drive) : "",
      driveRoot,
      picker: rooms.length > 1,
      drives: rooms.map(withSlash),
    });
  }
  if (!isRelayed(url.pathname))
    return json({ ok: false, error: `Not found: ${url.pathname}` }, 404);
  const identityHeaders: Record<string, string> = {
    [identityHeaderName()]: identity.token,
    "VVS-User": identity.user.username,
  };
  if (drive) identityHeaders["VVS-Drive"] = encodeVvsDrive(drive);
  return relayToAdapter(request, url, identityHeaders);
}

function isPublicAsset(path: string): boolean {
  return PUBLIC_EXACT.has(path) || PUBLIC_ASSET_RE.test(path);
}

async function handlePage(request: Request, url: URL): Promise<Response | null> {
  const path = url.pathname.replace(/\/+$/, "") || "/";
  const serverFn = path.startsWith("/_serverFn");
  if (serverFn && !sameOrigin(request)) return json({ ok: false, error: "csrf" }, 403);
  const session = await currentSession(request);
  if (session.state === "unavailable") {
    return new Response("The sign-in service is not available. Try again in a minute.", {
      status: 503,
      headers: noStore(new Headers({ "content-type": "text/plain; charset=utf-8" })),
    });
  }
  const signedIn = session.state === "active";
  const mustChange = signedIn && session.passwordChangeRequired;
  const clear = new Headers();
  if (!signedIn && readCookies(request).has(SESSION_COOKIE)) {
    clear.append("set-cookie", clearCookie(SESSION_COOKIE));
  }
  if (path === LOGIN_PATH) {
    if (signedIn) return redirect(mustChange ? PASSWORD_PATH : "/");
    return null;
  }
  if (!signedIn) {
    if (serverFn || !isSafeMethod(request.method)) return loginRequired();
    return redirect(LOGIN_PATH, clear);
  }
  if (path === PASSWORD_PATH) return null;
  if (mustChange) {
    if (serverFn || !isSafeMethod(request.method)) return passwordRequired();
    return redirect(PASSWORD_PATH);
  }
  // An account of another app only gets the page that says so.
  if (!session.member) {
    if (path === NO_ACCESS_PATH) return null;
    if (serverFn || !isSafeMethod(request.method)) return noAccess();
    return redirect(NO_ACCESS_PATH);
  }
  if (path === NO_ACCESS_PATH) return redirect("/");
  // The administration page is for administrators only; the services check
  // every call again, this only keeps others from a page that cannot work.
  if (path === ADMIN_PATH && !session.user.roles.includes(ADMIN_ROLE)) return redirect("/");
  return null;
}

/**
 * The login gate. Returns the response for a request it decides, or null to
 * let the app render it (signed-in pages, the login page, public assets). With
 * the gate off (vivesecbox mode without AUTH_GATE=on) it only answers
 * /auth/session, so the UI can tell the modes apart; everything else is left
 * to the existing demo proxy.
 */
export async function handleLoginGate(request: Request): Promise<Response | null> {
  const url = new URL(request.url);
  const path = url.pathname;
  if (gateMode() === "off") {
    return path === "/auth/session" ? json({ ok: true, standalone: false }) : null;
  }
  if (AMBIGUOUS_PATH_RE.test(path)) return json({ ok: false, error: "bad_path" }, 400);
  if (path === "/auth" || path.startsWith("/auth/")) return handleAuthEndpoint(request, path);
  if (path.startsWith("/api/")) {
    return path.startsWith("/api/v1/")
      ? handleApi(request, url)
      : json({ ok: false, error: "not_found" }, 404);
  }
  if (isPublicAsset(path)) return null;
  return handlePage(request, url);
}
