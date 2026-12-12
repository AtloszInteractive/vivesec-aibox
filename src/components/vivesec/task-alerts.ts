/* R-A1: telling the user a background job ended while they were elsewhere.

   The job list keeps the durable mark (seen_ts on the box: a reload or another
   tab sees the same unseen jobs). What lives here is the one-off notice, which
   must not repeat for the same job across tabs or after a reload. */

import type { BackgroundJob } from "@/lib/api/rag.functions";

const NOTICE_KEY = "vivesec.jobNotices";
const NOTICE_KEEP = 200;
const claimedHere = new Set<string>();

export const isActiveJob = (status: string | undefined) =>
  status === "queued" || status === "running";

/** A job the user has not looked at yet. A task that failed or was interrupted
 *  counts as well (its panel can be opened, which marks it seen), and so does a
 *  scheduled run; other failed jobs cannot be marked seen, so they never raise a flag. */
export function needsAttention(job: BackgroundJob): boolean {
  if (job.seen_ts) return false;
  if (job.status === "done") return true;
  // A scheduled run that failed or did not run: the box marks it seen already when its
  // schedule does not notify about failures (adapter `notify`).
  return (
    (job.kind === "office_task" || !!job.schedule_id) &&
    (job.status === "error" || job.status === "interrupted")
  );
}

/** True for the first caller of a (kind, job) pair across this browser's tabs. */
export function claimNotice(kind: "toast" | "system", jobId: string): boolean {
  const key = `${kind}:${jobId}`;
  if (claimedHere.has(key)) return false;
  claimedHere.add(key);
  try {
    const raw = window.localStorage.getItem(NOTICE_KEY);
    const known: unknown = raw ? JSON.parse(raw) : [];
    const list = Array.isArray(known)
      ? known.filter((x): x is string => typeof x === "string")
      : [];
    if (list.includes(key)) return false;
    list.push(key);
    window.localStorage.setItem(NOTICE_KEY, JSON.stringify(list.slice(-NOTICE_KEEP)));
  } catch {
    // Storage blocked (a tile iframe): the in-memory claim above still holds for this tab.
  }
  return true;
}

/** The browser's own notification may only be asked for in a top-level page:
 *  in the ViVeSecBox tile's iframe it is not allowed, so nothing is offered. */
export function canAskSystemNotice(): boolean {
  try {
    return (
      typeof Notification !== "undefined" &&
      Notification.permission === "default" &&
      window.top === window.self
    );
  } catch {
    return false;
  }
}

export function systemNoticeAllowed(): boolean {
  try {
    return typeof Notification !== "undefined" && Notification.permission === "granted";
  } catch {
    return false;
  }
}

export function showSystemNotice(title: string, body: string, tag: string) {
  try {
    if (!systemNoticeAllowed()) return;
    const notice = new Notification(title, { body, tag });
    notice.onclick = () => {
      window.focus();
      notice.close();
    };
  } catch {
    // Not permitted here (iframe, insecure origin): the in-page flag is enough.
  }
}

export async function askSystemNotice(): Promise<boolean> {
  try {
    return (await Notification.requestPermission()) === "granted";
  } catch {
    return false;
  }
}
