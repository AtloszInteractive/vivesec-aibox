// Stale-tab detection for the box-served (SSR) UI. A release swaps the bundle
// under an open tab, which keeps running the old code until it reloads, so the
// tab asks the server which bundle it would serve now (version.json, written
// by vite.config.ts) and offers a reload when that differs from its own build.
// Not used under the ViVeSec embedding: the host owns that bundle's updates.
import { useCallback, useEffect, useRef, useState } from "react";

import { appKey, reloadApp } from "@/lib/app-switch";
import { UI_BUILD } from "@/lib/build-info";
import { isEmbedded } from "@/lib/rag/adapter-client";

const CHECK_INTERVAL_MS = 5 * 60_000;
// auth/client.ts forgets these two on sign-in/out by their suffix: keep the names in step.
const DRAFT_KEY = "vivesec.reloadDraft";

/** Label of the bundle the server serves now; null when it cannot be told. */
export async function servedUiLabel(): Promise<string | null> {
  try {
    const response = await fetch(`${import.meta.env.BASE_URL}version.json`, { cache: "no-store" });
    if (!response.ok) return null;
    const body = (await response.json()) as { label?: unknown };
    return typeof body.label === "string" && body.label ? body.label : null;
  } catch {
    return null;
  }
}

/**
 * True once the server serves a different UI build than this tab runs.
 * `recheckKey` forces a check when it changes (e.g. the box came back online
 * after a restart); visibility, focus and a slow timer trigger the rest.
 */
export function useUiUpdateAvailable(recheckKey?: unknown): boolean {
  const [available, setAvailable] = useState(false);
  const inFlight = useRef(false);

  const check = useCallback(async () => {
    if (inFlight.current || isEmbedded() || document.visibilityState === "hidden") return;
    inFlight.current = true;
    try {
      const served = await servedUiLabel();
      if (served && served !== UI_BUILD.label) setAvailable(true);
    } finally {
      inFlight.current = false;
    }
  }, []);

  useEffect(() => {
    void check();
  }, [check, recheckKey]);

  useEffect(() => {
    const onVisible = () => {
      if (document.visibilityState === "visible") void check();
    };
    const id = window.setInterval(() => void check(), CHECK_INTERVAL_MS);
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("focus", onVisible);
    return () => {
      window.clearInterval(id);
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("focus", onVisible);
    };
  }, [check]);

  return available;
}

/** Keeps the unsent draft of this tab (empty: forgets it). Session storage is
 *  shared by the frames of one origin in a tab, so a draft survives the page
 *  being reloaded and the ViVeSecBox redrawing its AI tab (R-Kö6). */
export function keepDraft(draft: string): void {
  try {
    if (draft.trim()) sessionStorage.setItem(appKey(DRAFT_KEY), draft);
    else sessionStorage.removeItem(appKey(DRAFT_KEY));
  } catch {
    // Storage may be unavailable; the draft then lives with the page only.
  }
}

/** Reloads the page, carrying an unsent draft (and on a tile the app chosen
 *  in the switcher) over to the new bundle. */
export function reloadKeepingDraft(draft: string): void {
  keepDraft(draft);
  reloadApp();
}

/** The draft kept by keepDraft (it stays kept until the input changes). */
export function keptDraft(): string {
  try {
    return sessionStorage.getItem(appKey(DRAFT_KEY)) ?? "";
  } catch {
    return "";
  }
}

const OPEN_JOB_KEY = "vivesec.openJob";

/** Keeps the job open in the result column for `drive` (null: none open). */
export function keepOpenJob(drive: string, jobId: string | null): void {
  try {
    if (jobId) sessionStorage.setItem(appKey(OPEN_JOB_KEY), JSON.stringify({ drive, jobId }));
    else sessionStorage.removeItem(appKey(OPEN_JOB_KEY));
  } catch {
    // Not kept: after a reload the job list is shown instead.
  }
}

/** The job kept open by keepOpenJob, with the drive it was open in. */
export function keptOpenJob(): { drive: string; jobId: string } | null {
  try {
    const kept = JSON.parse(sessionStorage.getItem(appKey(OPEN_JOB_KEY)) ?? "null") as {
      drive?: unknown;
      jobId?: unknown;
    } | null;
    return kept && typeof kept.drive === "string" && typeof kept.jobId === "string" && kept.jobId
      ? { drive: kept.drive, jobId: kept.jobId }
      : null;
  } catch {
    return null;
  }
}
