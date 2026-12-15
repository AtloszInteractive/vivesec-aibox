import { translateActive } from "@/components/vivesec/active-lang";
import { getBoxShutdown, shutdownSourceText } from "./box-shutdown";

/**
 * The ViVeSecBox frame socket (globalThis.frameSocketFetcher) is not bound to
 * fetch's contract: it may reject an HTTP error answer instead of resolving
 * it, and not always with an Error. Without this, the box's error code (e.g.
 * `no_drive`) is lost and the app can only say "bridge error".
 *
 * A rejected Response-like value is handed back as the answer, so the usual
 * status handling runs. A value that carries the AI Box's JSON answer (its
 * `error`, `code`, `column`, under any of the usual keys) is handed back as a
 * Response with that answer, so the caller reads the error as over fetch.
 * Anything else becomes an Error whose message keeps the error code and the
 * HTTP status where the value carries them, or FRAME_REFUSED_TEXT.
 */
export function frameRejection(reason: unknown): Response {
  if (isResponseLike(reason)) return reason;
  if (reason instanceof Error) throw reason;
  const answer = boxAnswer(reason);
  if (answer) {
    const status = statusOf(reason) ?? 400;
    return new Response(JSON.stringify(answer), {
      status: status >= 400 && status <= 599 ? status : 400,
      headers: { "Content-Type": "application/json" },
    });
  }
  const text = describe(reason);
  if (text === FRAME_REFUSED_TEXT) throw new FrameRefusedError();
  throw new Error(text);
}

/** English source text (i18n key) of a refusal the frame socket gave no reason for. */
export const FRAME_REFUSED_TEXT =
  "The AI Box refused the request, but the ViVeSecBox did not pass on the reason.";

/**
 * AL1: the frame socket rejected the box's error answers without their body (a chat
 * answer that failed after 11 minutes showed only FRAME_REFUSED_TEXT). This media type
 * parameter in Accept (a header the frame socket carries) asks the adapter and the
 * tunnel gateway for a JSON error answer as a 200 with its status under
 * ERRORS_STATUS_KEY; errorFromBody turns it back into the error it was.
 */
export const ERRORS_IN_BODY = "application/json;vivesec-errors=body";
export const ERRORS_STATUS_KEY = "vivesec_http_status";
/** The real frame socket does not pass the Accept parameter on (a refused save of a
 *  learnt source still lost its reason): the same ask goes as the first member of a
 *  JSON object body too. The adapter and the gateway take it off byte for byte. */
export const ERRORS_FIELD = '"vivesec_errors":"body"';

/** The request with ERRORS_IN_BODY added to its Accept header and ERRORS_FIELD to
 *  its JSON object body. */
export function withErrorsInBody(init?: RequestInit): RequestInit {
  const headers = new Headers(init?.headers);
  const accept = headers.get("Accept");
  headers.set("Accept", accept ? `${accept}, ${ERRORS_IN_BODY}` : `*/*, ${ERRORS_IN_BODY}`);
  const body = init?.body;
  if (typeof body !== "string" || !body.startsWith("{")) return { ...init, headers };
  const rest = body.slice(1);
  return {
    ...init,
    headers,
    body: rest.startsWith("}") ? `{${ERRORS_FIELD}${rest}` : `{${ERRORS_FIELD},${rest}`,
  };
}

/** A 200 that carries an error answer (ERRORS_STATUS_KEY) as the error response it
 *  was; any other answer as it came. */
export async function errorFromBody(res: Response): Promise<Response> {
  if (!res || res.status !== 200 || typeof res.clone !== "function") return res;
  const type = res.headers?.get?.("content-type") ?? "";
  if (!type.includes("json")) return res;
  let body: unknown;
  try {
    body = await res.clone().json();
  } catch {
    return res;
  }
  const status =
    body && typeof body === "object" ? (body as Record<string, unknown>)[ERRORS_STATUS_KEY] : null;
  if (typeof status !== "number" || status < 400 || status > 599) return res;
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

/**
 * A refusal without a reason. Its message is already in the shown language,
 * and says the box is shutting down or restarting when its status reports so
 * (the frame socket drops the 409 box_shutting_down body).
 */
export class FrameRefusedError extends Error {
  constructor() {
    const shutdown = getBoxShutdown();
    super(translateActive(shutdown ? shutdownSourceText(shutdown) : FRAME_REFUSED_TEXT));
    this.name = "FrameRefusedError";
  }
}

const BODY_KEYS = ["body", "data", "response", "responseText", "responseBody", "payload", "detail"];

function statusOf(reason: unknown): number | undefined {
  if (!reason || typeof reason !== "object") return undefined;
  const r = reason as Record<string, unknown>;
  for (const key of ["status", "statusCode", "code"]) {
    const v = r[key];
    if (typeof v === "number" && v >= 100 && v <= 599) return v;
  }
  const inner = r.response;
  return inner && typeof inner === "object" && inner !== reason ? statusOf(inner) : undefined;
}

/** The AI Box's JSON answer ({ok: false, error, ...}) the rejection carries, if any. */
function boxAnswer(value: unknown, depth = 0): Record<string, unknown> | undefined {
  if (depth > 3 || value == null) return undefined;
  if (typeof value === "string") {
    const s = value.trim();
    if (!s.startsWith("{")) return undefined;
    try {
      return boxAnswer(JSON.parse(s), depth + 1);
    } catch {
      return undefined;
    }
  }
  if (value instanceof ArrayBuffer || ArrayBuffer.isView(value)) {
    try {
      const bytes =
        value instanceof ArrayBuffer
          ? new Uint8Array(value)
          : new Uint8Array(value.buffer, value.byteOffset, value.byteLength);
      return boxAnswer(new TextDecoder().decode(bytes), depth + 1);
    } catch {
      return undefined;
    }
  }
  if (typeof value !== "object") return undefined;
  const r = value as Record<string, unknown>;
  if (typeof r.error === "string" && r.error.trim() && (r.ok === false || "code" in r)) {
    return r;
  }
  for (const key of BODY_KEYS) {
    const found = r[key] !== value ? boxAnswer(r[key], depth + 1) : undefined;
    if (found) return found;
  }
  return undefined;
}

function isResponseLike(value: unknown): value is Response {
  if (!value || typeof value !== "object") return false;
  const v = value as { status?: unknown; json?: unknown; text?: unknown };
  return (
    typeof v.status === "number" && typeof v.json === "function" && typeof v.text === "function"
  );
}

function describe(reason: unknown): string {
  if (typeof reason === "string" && reason.trim()) return reason.trim();
  if (reason && typeof reason === "object") {
    const r = reason as Record<string, unknown>;
    const code =
      errorCode(r.error) ?? BODY_KEYS.map((key) => errorCode(r[key])).find((c) => c !== undefined);
    const message =
      typeof r.message === "string" && r.message.trim() ? r.message.trim() : undefined;
    const status = statusOf(reason);
    const text = code ?? message ?? (typeof r.statusText === "string" ? r.statusText : undefined);
    if (text && status) return `${text} (HTTP ${status})`;
    if (text) return text;
    if (status) return `HTTP ${status}`;
  }
  // Only the shape, never a value: the next test run shows what the frame socket gives.
  console.warn("[frame] unreadable refusal", shape(reason));
  return FRAME_REFUSED_TEXT;
}

function shape(value: unknown): string {
  if (value === null) return "null";
  if (typeof value !== "object") return typeof value;
  const name = (value as object).constructor?.name ?? "object";
  return `${name} {${Object.keys(value as object)
    .slice(0, 20)
    .join(", ")}}`;
}

/** The `error` of a box answer, given as the answer itself, its JSON text or a string. */
function errorCode(value: unknown): string | undefined {
  if (typeof value === "string") {
    const s = value.trim();
    if (s.startsWith("{")) {
      try {
        return errorCode(JSON.parse(s));
      } catch {
        return undefined;
      }
    }
    // A page or a long text is no error code.
    if (!s || s.startsWith("<") || s.length > 300) return undefined;
    return s;
  }
  if (value && typeof value === "object") {
    const e = (value as { error?: unknown }).error;
    return typeof e === "string" && e.trim() ? e.trim() : undefined;
  }
  return undefined;
}
