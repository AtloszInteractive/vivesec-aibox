/**
 * The shutdown or restart the box reports in its status (adapter
 * service.shutdown_block). Kept here so a refusal raised far from the status
 * probe (the frame socket's, a task start) can still say why.
 */
export type BoxShutdown = { phase: string; action: "poweroff" | "reboot" | null };

let current: BoxShutdown | null = null;

export function readBoxShutdown(raw: unknown): BoxShutdown | null {
  if (!raw || typeof raw !== "object") return null;
  const r = raw as { phase?: unknown; action?: unknown };
  return {
    phase: typeof r.phase === "string" ? r.phase : "draining",
    action: r.action === "reboot" || r.action === "poweroff" ? r.action : null,
  };
}

export function setBoxShutdown(value: BoxShutdown | null): void {
  current = value;
}

export function getBoxShutdown(): BoxShutdown | null {
  return current;
}

export const SHUTTING_DOWN_TEXT =
  "The AI Box is shutting down and takes no new tasks. Try again after it is back.";
export const RESTARTING_TEXT =
  "The AI Box is restarting and takes no new tasks. Try again after it is back.";

/** English source text of a refusal caused by the shutdown, worded by what the box reports. */
export function shutdownSourceText(state: BoxShutdown | null = current): string {
  return state?.action === "reboot" ? RESTARTING_TEXT : SHUTTING_DOWN_TEXT;
}
