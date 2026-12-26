import { apiFetch, purposeFields } from "./adapter-client";

export type VideoState = "waiting" | "queued" | "analyzing" | "ready" | "failed";
export type Video = {
  id: string;
  path: string;
  name: string;
  size: number;
  modified: number;
  state: VideoState;
  progress: number;
  stale: boolean;
  reason: string | null;
  seconds: number | null;
  transcript: "off" | "pending" | "none" | "ready" | "failed";
  language: string | null;
  camera: string;
  recorded_at: string | null;
  labels: { label: string; max_at_once: number; spans: [number, number][] }[];
};
export type VideoSegment = { start: number; end: number; text: string };
export type VideoSummary = {
  state: "none" | "running" | "ready" | "failed";
  text: string;
  points: { at: number; text: string }[];
  language: string | null;
};
export type VideoHit = {
  id: string;
  path: string;
  name: string;
  camera: string;
  recorded_at: string | null;
  start: number;
  end: number;
  at?: number;
  thumb?: number;
  text?: string;
};
export type VideoSearchResult = {
  image: VideoHit[];
  speech: VideoHit[];
  searched: number;
  not_ready: number;
};

export class VideoError extends Error {
  constructor(
    readonly code: string,
    readonly status: number,
  ) {
    super(code);
    this.name = "VideoError";
  }
}

async function call<T>(drive: string, endpoint: string, body: object): Promise<T> {
  let response: Response;
  try {
    response = await apiFetch(`/api/v1/ui/video/${endpoint}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Demo-Drive": drive },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(15000),
    });
  } catch {
    throw new VideoError("network", 0);
  }
  const json = await response.json().catch(() => null);
  if (!response.ok || !json || json.ok !== true) {
    throw new VideoError(typeof json?.error === "string" ? json.error : "unknown", response.status);
  }
  return json as T;
}

export async function videoList(drive: string, path: string): Promise<Video[]> {
  return (await call<{ videos: Video[] }>(drive, "list", { path })).videos;
}
export async function videoGet(drive: string, id: string): Promise<Video> {
  return (await call<{ video: Video }>(drive, "get", { id })).video;
}
export async function videoMeta(
  drive: string,
  id: string,
  camera: string,
  recorded_at: string | null,
): Promise<Video> {
  return (await call<{ video: Video }>(drive, "meta", { id, camera, recorded_at })).video;
}
export async function videoRetry(drive: string, id: string): Promise<Video> {
  return (await call<{ video: Video }>(drive, "retry", { id })).video;
}
export async function videoTranscript(drive: string, id: string): Promise<VideoSegment[]> {
  return (await call<{ segments: VideoSegment[] }>(drive, "transcript", { id })).segments;
}
export async function videoSummary(
  drive: string,
  id: string,
  start = false,
): Promise<VideoSummary> {
  return call<VideoSummary>(drive, "summary", start ? { id, start: true } : { id });
}
export async function videoSearch(
  drive: string,
  query: string,
  path: string | undefined,
  sources: ("image" | "speech")[],
): Promise<VideoSearchResult> {
  return call<VideoSearchResult>(drive, "search", { query, path, sources, ...purposeFields() });
}

type Translate = (text: string) => string;
export function videoStateText(video: Video, tm: Translate): string {
  const states: Record<VideoState, string> = {
    waiting: "Video analysis is waiting",
    queued: "Video analysis is queued",
    analyzing: "Video analysis is running",
    ready: "Video analysis is ready",
    failed: "Video analysis failed",
  };
  return tm(states[video.state] ?? "Video analysis failed");
}

export function videoErrorText(code: string, tm: Translate): string {
  const errors: Record<string, string> = {
    not_a_video: "This file is not a video.",
    no_video_stream: "This file has no video stream.",
    too_long: "This video is longer than the allowed duration.",
    too_many_pixels: "The video resolution exceeds the allowed limit.",
    timeout: "Video analysis timed out.",
    crashed: "Video analysis stopped unexpectedly.",
    no_space: "There is not enough storage space for video analysis.",
    internal: "Video analysis encountered an internal error.",
    query_not_allowed:
      "This search is not allowed because it asks about sensitive personal traits.",
    too_many_videos: "There are too many videos to search. Choose a narrower folder.",
    video_unavailable: "The video service is unavailable.",
    not_ready: "The requested video analysis is not ready yet.",
    not_failed: "This video is not eligible for retry.",
    not_allowed: "You are not allowed to change this video.",
    invalid_request: "The video request is invalid.",
    "not-found": "The video is unavailable or has been deleted.",
    network: "The AI Box could not be reached.",
    busy: "The video service is busy. Try again shortly.",
    queue_full: "The video analysis queue is full.",
    storage: "Video storage is unavailable.",
    overload: "The video service is overloaded. Try again shortly.",
    playback: "The video could not be played.",
    purpose_required: "Give the case reference or the legal basis first (chat header).",
  };
  return tm(errors[code] ?? "The video operation failed.");
}

/** Elapsed time and, when available, the local recording clock. */
export function videoTime(seconds: number, recordedAt?: string | null): string {
  const total = Math.max(0, Math.floor(Number.isFinite(seconds) ? seconds : 0));
  const elapsed = `${Math.floor(total / 3600)
    .toString()
    .padStart(2, "0")}:${Math.floor((total % 3600) / 60)
    .toString()
    .padStart(2, "0")}:${(total % 60).toString().padStart(2, "0")}`;
  if (!recordedAt) return elapsed;
  const date = new Date(recordedAt);
  if (Number.isNaN(date.getTime())) return elapsed;
  date.setSeconds(date.getSeconds() + total);
  return `${elapsed} · ${date.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" })}`;
}

export function videoMediaUrl(id: string, part: "stream" | number): string {
  if (!/^[0-9a-f]{32}$/.test(id)) return "";
  if (part !== "stream" && (!Number.isSafeInteger(part) || part < 0)) return "";
  return `/api/v1/ui/video/${id}/${part === "stream" ? "stream" : `thumb/${part}`}`;
}
