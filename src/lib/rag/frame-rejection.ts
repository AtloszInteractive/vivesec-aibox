/**
 * The ViVeSecBox frame socket (globalThis.frameSocketFetcher) is not bound to
 * fetch's contract: it may reject an HTTP error answer instead of resolving
 * it, and not always with an Error. Without this, the box's error code (e.g.
 * `no_drive`) is lost and the app can only say "bridge error".
 *
 * A rejected Response-like value is handed back as the answer, so the usual
 * status handling runs. Anything else becomes an Error whose message keeps
 * the box's error code and the HTTP status where the value carries them.
 */
export function frameRejection(reason: unknown): Response {
  if (isResponseLike(reason)) return reason;
  if (reason instanceof Error) throw reason;
  throw new Error(describe(reason));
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
    const code = errorCode(r.error) ?? errorCode(r.body) ?? errorCode(r.data);
    const message =
      typeof r.message === "string" && r.message.trim() ? r.message.trim() : undefined;
    const status = typeof r.status === "number" ? r.status : undefined;
    const text = code ?? message ?? (typeof r.statusText === "string" ? r.statusText : undefined);
    if (text && status) return `${text} (HTTP ${status})`;
    if (text) return text;
    if (status) return `HTTP ${status}`;
  }
  return "frame transport error";
}

/** The `error` of a box answer, given as the answer itself, its JSON text or a string. */
function errorCode(value: unknown): string | undefined {
  if (typeof value === "string") {
    const s = value.trim();
    if (!s) return undefined;
    if (s.startsWith("{")) {
      try {
        return errorCode(JSON.parse(s));
      } catch {
        return s;
      }
    }
    return s;
  }
  if (value && typeof value === "object") {
    const e = (value as { error?: unknown }).error;
    return typeof e === "string" && e.trim() ? e.trim() : undefined;
  }
  return undefined;
}
