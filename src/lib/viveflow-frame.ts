// ViveFlow (AI1Q's SuperAgent) on a ViVeSecBox tile.
//
// Behind the box's own web front ViveFlow opens in a tab of its own, on its own HTTPS port.
// A ViVeSecBox user's browser may not reach the box at all: everything of a tile goes through
// the frame socket, which carries GET and POST with a JSON body and nothing else. So the page
// of ViveFlow runs in a frame inside this page, unchanged but for its addresses, and what it
// asks for goes over this bridge to the tunnel gateway (matrix_tunnel/viveflow.py), which
// keeps the ViveFlow session and makes the requests on the box. The frame is sandboxed
// without an origin: another program's page must not reach this app, its storage or its calls.
//
//   ViveFlow's page + viveflow-shim.js --port--> this module --frame socket--> gateway
//
// Not through the tile: what loads ES modules (the document editors) and ViveFlow's apps,
// which are pages of their own; both say so.

import { channelFetch } from "@/lib/rag/frame-channel";
import { errorFromBody, withErrorsInBody } from "@/lib/rag/frame-rejection";
import shim from "./viveflow-shim.js?raw";

/** The frame socket is safe up to about 3.5 MB a request; base64 adds a third. */
export const PART_BYTES = 1_500_000;
const CALL_TIMEOUT_MS = 310_000;
const POLL_TIMEOUT_MS = 45_000;
const POLL_RETRY_MS = 1_500;
const POLL_FAILURES = 20;

export type FlowRequest = {
  method: string;
  path: string;
  type: string;
  accept: string;
  body: ArrayBuffer | null;
};

export type FlowAnswer = {
  status: number;
  type: string;
  disposition: string;
  location: string;
  body: Uint8Array<ArrayBuffer>;
};

export type FlowSocketEvents = {
  open: () => void;
  text: (data: string) => void;
  bytes: (data: ArrayBuffer) => void;
  close: (code: number, reason: string) => void;
};

export type FlowSocket = {
  send: (data: string | Promise<ArrayBuffer>) => void;
  close: () => void;
};

/** The account may not use ViveFlow (any more). */
export const REFUSED = new Set([
  "viveflow_forbidden",
  "viveflow_license",
  "tunnel_user_unknown",
  "identity not accepted",
]);

/** A refusal of the gateway or the sign-in service: its error code. */
export class FlowError extends Error {
  constructor(readonly code: string) {
    super(code);
    this.name = "FlowError";
  }
}

export function toBase64(bytes: Uint8Array): string {
  let text = "";
  for (let at = 0; at < bytes.length; at += 0x8000)
    text += String.fromCharCode(...bytes.subarray(at, at + 0x8000));
  return btoa(text);
}

export function fromBase64(text: string): Uint8Array<ArrayBuffer> {
  const raw = atob(text);
  const bytes = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i += 1) bytes[i] = raw.charCodeAt(i);
  return bytes;
}

function randomId(): string {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) =>
    b.toString(16).padStart(2, "0"),
  ).join("");
}

/** The answer of `call`: one line of JSON, then the body. */
export function splitAnswer(data: Uint8Array<ArrayBuffer>): FlowAnswer {
  const end = data.indexOf(10);
  if (end < 0) throw new FlowError("viveflow_unavailable");
  const head = JSON.parse(new TextDecoder().decode(data.subarray(0, end))) as Omit<
    FlowAnswer,
    "body"
  >;
  return { ...head, body: data.slice(end + 1) };
}

/** Requests and WebSockets of one ViveFlow page over the frame socket. */
export class FlowChannel {
  private readonly page = randomId();
  private readonly sockets = new Map<number, FlowSocketEvents>();
  private readonly files = new Map<string, Promise<FlowAnswer>>();
  private lastSocket = 0;
  private seen = 0;
  private polling = false;
  private ended = false;

  constructor(
    private readonly fetcher: typeof fetch,
    private readonly prefix: string,
  ) {}

  private async post(rest: string, body: unknown, timeout = CALL_TIMEOUT_MS): Promise<Response> {
    const init = withErrorsInBody({
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(timeout),
    });
    const res = await errorFromBody(await channelFetch(this.fetcher, this.prefix + rest, init));
    if (res.ok) return res;
    let code = "";
    try {
      code = String(((await res.json()) as { error?: unknown }).error ?? "");
    } catch {
      // No JSON: the tunnel itself answered.
    }
    throw new FlowError(code || "viveflow_unavailable");
  }

  request(request: FlowRequest): Promise<FlowAnswer> {
    // The program's own files are the same for the whole life of the page.
    const file = request.method === "GET" && /^\/(static|brand)\//.test(request.path);
    const known = file ? this.files.get(request.path) : undefined;
    if (known) return known;
    const answer = this.send(request);
    if (file) {
      this.files.set(request.path, answer);
      answer.catch(() => this.files.delete(request.path));
    }
    return answer;
  }

  private async send(request: FlowRequest): Promise<FlowAnswer> {
    const { method, path, type, accept } = request;
    const body = new Uint8Array(request.body ?? new ArrayBuffer(0));
    const call: Record<string, unknown> = { method, path, type, accept };
    if (body.length > PART_BYTES) {
      const id = randomId();
      for (let seq = 0; seq * PART_BYTES < body.length; seq += 1) {
        const data = toBase64(body.subarray(seq * PART_BYTES, (seq + 1) * PART_BYTES));
        await this.post("part", { id, seq, data });
      }
      call.parts = id;
    } else if (body.length) {
      call.body = toBase64(body);
    }
    const res = await this.post("call", call);
    return splitAnswer(new Uint8Array(await res.arrayBuffer()));
  }

  socket(path: string, events: FlowSocketEvents): FlowSocket {
    const id = (this.lastSocket += 1);
    const name = { page: this.page, socket: id };
    this.sockets.set(id, events);
    const lose = () => {
      if (this.sockets.delete(id)) events.close(1006, "");
    };
    // One after the other: the messages must arrive in the order they were sent.
    let line: Promise<unknown> = this.post("ws/open", { ...name, path })
      .then(() => this.poll())
      .catch(lose);
    return {
      send: (data) => {
        line = line
          .then(async () => {
            if (!this.sockets.has(id)) return;
            const message =
              typeof data === "string"
                ? { text: data }
                : { data: toBase64(new Uint8Array(await data)) };
            await this.post("ws/send", { ...name, ...message });
          })
          .catch(lose);
      },
      close: () => {
        line = line
          .then(() => this.post("ws/close", name))
          .catch(() => undefined)
          .then(() => {
            if (this.sockets.delete(id)) events.close(1000, "");
          });
      },
    };
  }

  /** One waiting request at a time, for every socket of the page. */
  private poll(): void {
    if (this.polling) return;
    this.polling = true;
    void (async () => {
      let failures = 0;
      while (!this.ended && this.sockets.size) {
        try {
          const ask = { page: this.page, ack: this.seen };
          const res = await this.post("ws/poll", ask, POLL_TIMEOUT_MS);
          const { events } = (await res.json()) as { events: [number, number, string, unknown][] };
          failures = 0;
          for (const [number, socket, kind, value] of events) {
            if (number <= this.seen) continue;
            this.seen = number;
            this.deliver(socket, kind, value);
          }
        } catch (reason) {
          failures += 1;
          const gone = reason instanceof FlowError && reason.code !== "viveflow_unavailable";
          if (gone || failures >= POLL_FAILURES) {
            this.loseAll();
            break;
          }
          await new Promise((resolve) => setTimeout(resolve, POLL_RETRY_MS));
        }
      }
      this.polling = false;
    })();
  }

  private deliver(socket: number, kind: string, value: unknown): void {
    const events = this.sockets.get(socket);
    if (!events) return;
    try {
      if (kind === "o") events.open();
      else if (kind === "m") events.text(String(value));
      else if (kind === "b") events.bytes(fromBase64(String(value)).buffer);
      else if (kind === "c") {
        this.sockets.delete(socket);
        const [code, reason] = value as [number, string];
        events.close(code, reason);
      }
    } catch (error) {
      // The page's own handler failed; the other messages still go out.
      console.error("[viveflow]", error);
    }
  }

  private loseAll(): void {
    const open = [...this.sockets.values()];
    this.sockets.clear();
    this.seen = 0;
    for (const events of open) events.close(1006, "");
  }

  end(): void {
    if (this.ended) return;
    this.ended = true;
    this.sockets.clear();
    void this.post("ws/bye", { page: this.page }).catch(() => undefined);
  }
}

// ------------------------------------------------------------------ the page

/** A script of ViveFlow for the frame: `location` cannot be replaced there and a module
 *  cannot be loaded, so both get the shim's stand-ins. */
export function rewriteScript(source: string): string {
  return source
    .replace(/\bwindow\.location\b/g, "window.__vfLocation")
    .replace(
      /(?<![\w$.])location(?=\.(?:href|origin|protocol|host|hostname|port|pathname|search|hash|assign|replace|reload)\b)/g,
      "window.__vfLocation",
    )
    .replace(/\bimport\((?=\s*['"`]\/)/g, "window.__vfImport(");
}

/** The text of an inline script element. */
const inline = (source: string) => source.replace(/<\/(script)/gi, "<\\/$1");

/** ViveFlow's page as one document: its scripts and styles inside, the shim first. */
export async function buildPage(
  html: string,
  load: (path: string) => Promise<string>,
  texts: { direct: string },
): Promise<string> {
  const page = new DOMParser().parseFromString(html, "text/html");
  const local = (address: string | null) => (address && /^\/(?!\/)/.test(address) ? address : null);
  const scripts = [...page.querySelectorAll("script")].map(async (script) => {
    const path = local(script.getAttribute("src"));
    if (script.hasAttribute("src") && !path) return;
    const source = path ? await load(path) : (script.textContent ?? "");
    script.removeAttribute("src");
    const kind = script.getAttribute("type");
    const code = !kind || /javascript/i.test(kind);
    script.textContent = inline(code ? rewriteScript(source) : source);
  });
  const links = [...page.querySelectorAll("link[href]")].map(async (link) => {
    const path = local(link.getAttribute("href"));
    if (!path) return;
    if (link.getAttribute("rel") !== "stylesheet") {
      link.remove();
      return;
    }
    const style = page.createElement("style");
    style.textContent = await load(path);
    link.replaceWith(style);
  });
  await Promise.all([...scripts, ...links]);
  for (const element of page.querySelectorAll("img[src], iframe[src], video[src], audio[src]")) {
    const path = local(element.getAttribute("src"));
    if (!path) continue;
    element.removeAttribute("src");
    element.setAttribute("data-vf-src", path);
  }
  const first = page.createElement("script");
  const known = JSON.stringify(texts).replace(/</g, "\\u003c");
  first.textContent = `window.__vfTexts = ${known};\n${inline(shim)}`;
  page.head.prepend(first);
  return `<!DOCTYPE html>${page.documentElement.outerHTML}`;
}

export type FlowHost = {
  /** The user signed out of ViveFlow, or its session ended for good. */
  leave: () => void;
  reload: () => void;
  failed: (error: unknown) => void;
  /** A document for the user to read outside the sandbox: the imprint, a PDF. */
  show: (path: string) => void;
};

type FromPage =
  | { kind: "request"; id: number; value: FlowRequest & { script?: boolean } }
  | { kind: "socket"; id: number; value: string }
  | { kind: "send"; id: number; value: string | ArrayBuffer }
  | { kind: "close"; id: number }
  | { kind: "show" | "failed"; value: string }
  | { kind: "leave" | "reload" };

/** Answers ViveFlow's page (viveflow-shim.js) on its port. The page is sandboxed: this is all
 *  it can ask of the app around it, and none of it reaches the app's own data. */
export function serveBridge(port: MessagePort, channel: FlowChannel, host: FlowHost): void {
  const sockets = new Map<number, FlowSocket>();
  const request = async (id: number, value: FlowRequest & { script?: boolean }) => {
    try {
      let answer = await channel.request(value);
      if (value.script && answer.status === 200) {
        const source = rewriteScript(new TextDecoder().decode(answer.body));
        answer = { ...answer, body: new TextEncoder().encode(source) };
      }
      port.postMessage({ id, answer });
    } catch (error) {
      // Lost while the page was open (the role, the licence): the user is told, not only the page.
      if (error instanceof FlowError && REFUSED.has(error.code)) host.failed(error);
      port.postMessage({ id, error: error instanceof Error ? error.message : String(error) });
    }
  };
  port.onmessage = ({ data }: MessageEvent<FromPage>) => {
    if (data.kind === "request") void request(data.id, data.value);
    else if (data.kind === "socket") {
      const tell =
        (event: string) =>
        (...args: unknown[]) =>
          port.postMessage({ socket: data.id, event, args });
      sockets.set(
        data.id,
        channel.socket(data.value, {
          open: tell("open"),
          text: tell("text"),
          bytes: tell("bytes"),
          close: (code, reason) => {
            sockets.delete(data.id);
            tell("close")(code, reason);
          },
        }),
      );
    } else if (data.kind === "send") {
      const { value } = data;
      sockets.get(data.id)?.send(typeof value === "string" ? value : Promise.resolve(value));
    } else if (data.kind === "close") sockets.get(data.id)?.close();
    else if (data.kind === "show") host.show(data.value);
    else if (data.kind === "failed") host.failed(new Error(data.value));
    else host[data.kind]();
  };
}

export function loadFile(channel: FlowChannel, path: string): Promise<FlowAnswer> {
  return channel
    .request({ method: "GET", path, type: "", accept: "", body: null })
    .then((answer) => {
      if (answer.status !== 200) throw new FlowError("viveflow_unavailable");
      return answer;
    });
}

/** The document for the sandboxed frame. `texts`: what the shim tells the user. */
export async function openFlowPage(
  channel: FlowChannel,
  texts: { direct: string },
): Promise<string> {
  const text = async (path: string) =>
    new TextDecoder().decode((await loadFile(channel, path)).body);
  return buildPage(await text("/"), text, texts);
}
