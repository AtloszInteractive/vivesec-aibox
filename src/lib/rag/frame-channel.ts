/**
 * The ViVeSecBox frame socket's channel to its parent page.
 *
 * globalThis.frameSocketFetcher hands every call to the ViVeSec page around the
 * frame. While that page has no channel to this frame it refuses the call
 * without sending it ("No active ParentFrameSocket"): right after the frame
 * (re)loads, and sometimes later (X46, and once after an app switch, 34/5).
 * Such a call is tried again for a while, as the bootloaders do at start; when
 * the channel stays away, the page is told (channel state "lost") so it can
 * offer a reload instead of looking like an AI Box that is offline. A call
 * that got an answer, or failed in any other way, is never repeated here.
 *
 * Every drop and recovery is kept in a small log in session storage: it
 * survives the reload, and the next start hands it to the adapter's log
 * (POST /api/v1/ui/client-log), so a drop on the ViVeSec tile can be read on
 * the box afterwards.
 */

const CHANNEL_DOWN = /parentframesocket/i;
/** How long a call waits for the channel at the start (the page may still be
 *  setting it up). */
export const CHANNEL_WAIT_MS = 20_000;
/** Once the channel has answered, a drop is waited out only this long: the
 *  ViVeSecBox may rebuild it within moments, otherwise the user is told. */
export const CHANNEL_REBUILD_WAIT_MS = 6_000;
const CHANNEL_RETRY_MS = 250;
const CHANNEL_RETRY_MAX_MS = 2_000;
/** A call that is not safe to repeat is tried again only when it was refused
 *  this soon, i.e. before it could have left the page. */
const REFUSED_BEFORE_SEND_MS = 1_000;

/** English source text (i18n key) shown wherever a call failed for the lost
 *  channel, instead of blaming the AI Box. */
export const CHANNEL_LOST_TEXT =
  "The connection to the ViVeSecBox was interrupted. Reload this tab to continue.";
const LOG_KEY = "vivesec.frameChannelLog";
const LOG_MAX = 30;

export type ChannelState = "up" | "lost";

export type ChannelEvent = {
  /** ISO time. */
  t: string;
  /** start, switch, reload, down, recovered, lost. */
  ev: string;
  path?: string;
  detail?: string;
  /** Milliseconds since the first failed attempt (recovered, lost). */
  ms?: number;
};

let state: ChannelState = "up";
/** The channel has carried a call in this page's life. */
let answeredOnce = false;
/** When a call last got an answer (Date.now()); 0: never. */
let lastAnswerAt = 0;
const listeners = new Set<(state: ChannelState) => void>();

/**
 * One call that got no answer through the frame socket while the channel itself
 * is not known to be down (AK26): it was refused after it could have left the
 * page (a slow answer the ViVeSec page gave up on), or other calls were answered
 * meanwhile. Its message does not match isChannelDown, so the page names this
 * call's failure instead of telling the user to reload the tab.
 */
export class FrameCallError extends Error {
  constructor(
    /** The path called (without the query). */
    readonly path: string,
    /** Milliseconds from sending the call to its refusal. */
    readonly ms: number,
    /** The frame socket's own words. */
    readonly detail: string,
  ) {
    super("frame socket call got no answer");
    this.name = "FrameCallError";
  }
}

type Reporter = (events: ChannelEvent[]) => void;
let reporter: Reporter | null = null;

/** Where a failed call is reported at once (the adapter's client log), besides
 *  the kept log that goes there with the next start. */
export function setChannelReporter(report: Reporter | null): void {
  reporter = report;
}

export function channelState(): ChannelState {
  return state;
}

export function onChannelState(listener: (state: ChannelState) => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function setState(next: ChannelState) {
  if (state === next) return;
  state = next;
  for (const listener of listeners) listener(next);
}

/** True when the frame socket refused the call because its channel is not up
 *  (the call never left the page). */
export function isChannelDown(reason: unknown): boolean {
  const text =
    typeof reason === "string"
      ? reason
      : reason instanceof Error
        ? reason.message
        : reason && typeof reason === "object" && typeof (reason as Error).message === "string"
          ? (reason as Error).message
          : "";
  return CHANNEL_DOWN.test(text);
}

function readLog(): ChannelEvent[] {
  try {
    const raw = JSON.parse(sessionStorage.getItem(LOG_KEY) ?? "[]") as unknown;
    return Array.isArray(raw) ? (raw as ChannelEvent[]) : [];
  } catch {
    return [];
  }
}

/** Notes an event of the channel (console and the kept log). */
export function noteChannel(ev: string, extra: Omit<ChannelEvent, "t" | "ev"> = {}): ChannelEvent {
  const entry: ChannelEvent = { t: new Date().toISOString(), ev, ...extra };
  if (ev === "down" || ev === "lost" || ev === "failed") console.warn("[frame-channel]", entry);
  else console.info("[frame-channel]", entry);
  try {
    const log = readLog();
    log.push(entry);
    sessionStorage.setItem(LOG_KEY, JSON.stringify(log.slice(-LOG_MAX)));
  } catch {
    // No storage: the console has it.
  }
  return entry;
}

/** The kept log (also on globalThis.vivesecFrameLog() for the console). */
export function channelLog(): ChannelEvent[] {
  return readLog();
}

/** Takes the kept log when it holds a drop or a failed call (and empties it);
 *  without one the log stays, so a later drop shows the switches and reloads
 *  before it. */
export function takeChannelTrouble(): ChannelEvent[] | null {
  const log = readLog();
  if (!log.some((e) => e.ev === "down" || e.ev === "lost" || e.ev === "failed")) return null;
  try {
    sessionStorage.removeItem(LOG_KEY);
  } catch {
    // Kept: sent again next time.
  }
  return log;
}

if (typeof window !== "undefined") {
  (globalThis as { vivesecFrameLog?: () => ChannelEvent[] }).vivesecFrameLog = channelLog;
}

function wait(ms: number, signal?: AbortSignal | null): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(signal.reason);
      return;
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      clearTimeout(timer);
      reject(signal?.reason);
    };
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

function shortPath(path: string): string {
  return path.split("?", 1)[0].slice(0, 120);
}

const answerWaiters = new Set<() => void>();

/** True when another call gets an answer within `ms`: the channel is alive. */
function answerWithin(ms: number): Promise<boolean> {
  return new Promise((resolve) => {
    const onAnswer = () => {
      clearTimeout(timer);
      answerWaiters.delete(onAnswer);
      resolve(true);
    };
    const timer = setTimeout(() => {
      answerWaiters.delete(onAnswer);
      resolve(false);
    }, ms);
    answerWaiters.add(onAnswer);
  });
}

/**
 * One call through the frame socket. A refusal for a missing channel is tried
 * again with a growing pause: for CHANNEL_WAIT_MS at the start, for
 * CHANNEL_REBUILD_WAIT_MS after the channel has worked (once only while it is
 * known lost, so a lost channel does not hold every call). A call that is not
 * a GET/HEAD (a chat question, a save) is repeated only when the refusal came
 * at once, before the call could have left the page; anything else is the
 * caller's.
 *
 * The channel is declared lost only when no other call got an answer meanwhile
 * (AK26). A refusal that came late, after the call could have left the page,
 * is first checked against the other calls for CHANNEL_REBUILD_WAIT_MS: when one
 * of them is answered, only this call failed (FrameCallError, logged at once).
 */
export async function channelFetch(
  tunnel: typeof fetch,
  path: string,
  init?: RequestInit,
): Promise<Response> {
  let firstDown = 0;
  let attempts = 0;
  const sentAt = Date.now();
  const method = (init?.method ?? "GET").toUpperCase();
  const idempotent = method === "GET" || method === "HEAD";
  for (;;) {
    let response: Response;
    const began = Date.now();
    try {
      response = await tunnel(path, init);
    } catch (reason) {
      if (!isChannelDown(reason)) throw reason;
      const now = Date.now();
      const waitMs = answeredOnce ? CHANNEL_REBUILD_WAIT_MS : CHANNEL_WAIT_MS;
      const detail = String((reason as Error)?.message ?? reason).slice(0, 200);
      const late = now - began > REFUSED_BEFORE_SEND_MS;
      if (!firstDown) {
        firstDown = now;
        if (state === "up") noteChannel("down", { path: shortPath(path), detail, ms: now - began });
      }
      const callFailed = (why: string) => {
        const entry = noteChannel("failed", {
          path: shortPath(path),
          detail: `${method} ${why}: ${detail}`,
          ms: now - sentAt,
        });
        if (reporter && !path.includes("client-log")) {
          try {
            reporter([entry]);
          } catch {
            // Best effort: the kept log has it.
          }
        }
        return new FrameCallError(shortPath(path), now - sentAt, detail);
      };
      const lose = () => {
        if (lastAnswerAt > firstDown) return callFailed("refused while other calls were answered");
        if (state !== "lost") {
          noteChannel("lost", { path: shortPath(path), ms: Date.now() - firstDown });
          setState("lost");
        }
        return reason;
      };
      if (late && !idempotent) {
        if (state !== "lost" && (await answerWithin(CHANNEL_REBUILD_WAIT_MS)))
          throw callFailed("refused after it was sent");
        throw lose();
      }
      if (state === "lost" || now - firstDown >= waitMs || init?.signal?.aborted) {
        throw lose();
      }
      const pause = Math.min(CHANNEL_RETRY_MS * 2 ** attempts, CHANNEL_RETRY_MAX_MS);
      attempts += 1;
      try {
        await wait(pause, init?.signal);
      } catch {
        // The caller's deadline ran out with the channel still away.
        throw lose();
      }
      continue;
    }
    if (firstDown || state === "lost") {
      noteChannel("recovered", {
        path: shortPath(path),
        ms: firstDown ? Date.now() - firstDown : 0,
      });
    }
    answeredOnce = true;
    lastAnswerAt = Date.now();
    for (const waiter of [...answerWaiters]) waiter();
    setState("up");
    return response;
  }
}
