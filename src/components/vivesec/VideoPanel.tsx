import { useEffect, useRef, useState, type MouseEvent } from "react";
import {
  VideoError,
  videoErrorText,
  videoGet,
  videoMediaUrl,
  videoMeta,
  videoRetry,
  videoStateText,
  videoSummary,
  videoTime,
  videoTranscript,
  type Video,
  type VideoSegment,
  type VideoSummary,
} from "@/lib/rag/video-client";
import { useLang } from "./i18n";

const button =
  "rounded border border-ink/30 px-3 py-1 focus-visible:outline focus-visible:outline-2";
const field = "w-full rounded border border-ink/30 bg-transparent px-2 py-1";
const objectNames: Record<string, string> = {
  person: "Person",
  bicycle: "Bicycle",
  car: "Car",
  motorcycle: "Motorcycle",
  bus: "Bus",
  truck: "Truck",
  backpack: "Backpack",
  handbag: "Handbag",
  suitcase: "Suitcase",
  dog: "Dog",
};

export function VideoPanel({
  drive,
  videoId,
  initialTime,
  searchMoments = [],
  fromSearch,
  writable,
  onClose,
}: {
  drive: string;
  videoId: string;
  initialTime: number;
  searchMoments?: number[];
  fromSearch: boolean;
  writable: boolean;
  onClose: () => void;
}) {
  const { tm } = useLang();
  const player = useRef<HTMLVideoElement>(null);
  const [video, setVideo] = useState<Video | null>(null);
  const [segments, setSegments] = useState<VideoSegment[]>([]);
  const [summary, setSummary] = useState<VideoSummary | null>(null);
  const [error, setError] = useState("");
  const [pollError, setPollError] = useState("");
  const [transcriptError, setTranscriptError] = useState("");
  const [summaryError, setSummaryError] = useState("");
  const [camera, setCamera] = useState("");
  const [recordedAt, setRecordedAt] = useState("");
  const [current, setCurrent] = useState(initialTime);
  const [mediaDuration, setMediaDuration] = useState(0);
  const [busy, setBusy] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const identity = useRef("");
  const metadataIdentity = useRef("");

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const key = JSON.stringify([drive, videoId, initialTime]);
    if (identity.current !== key) {
      identity.current = key;
      setVideo(null);
      setSegments([]);
      setSummary(null);
      setError("");
      setPollError("");
      setTranscriptError("");
      setSummaryError("");
      setCurrent(initialTime);
      setMediaDuration(0);
      setBusy(false);
    }
    const metadataKey = JSON.stringify([drive, videoId]);
    async function poll() {
      let failed = false;
      try {
        const next = await videoGet(drive, videoId);
        if (cancelled) return;
        setVideo(next);
        setPollError("");
        if (metadataIdentity.current !== metadataKey) {
          setCamera(next.camera ?? "");
          setRecordedAt(next.recorded_at ?? "");
          metadataIdentity.current = metadataKey;
        }
        let runningSummary = false;
        if (next.transcript === "ready") {
          try {
            const data = await videoTranscript(drive, videoId);
            if (cancelled) return;
            setSegments(data);
            setTranscriptError("");
          } catch (e) {
            if (cancelled) return;
            setTranscriptError(e instanceof VideoError ? e.code : "unknown");
            failed = true;
          }
          try {
            const data = await videoSummary(drive, videoId);
            if (cancelled) return;
            setSummary(data);
            setSummaryError("");
            runningSummary = data.state === "running";
          } catch (e) {
            if (cancelled) return;
            setSummaryError(e instanceof VideoError ? e.code : "unknown");
            failed = true;
          }
        } else {
          setSegments([]);
          setSummary(null);
          setTranscriptError("");
          setSummaryError("");
        }
        if (
          ["waiting", "queued", "analyzing"].includes(next.state) ||
          next.transcript === "pending" ||
          runningSummary ||
          failed
        ) {
          timer = setTimeout(
            poll,
            failed ? (document.hidden ? 30000 : 15000) : document.hidden ? 15000 : 3000,
          );
        }
      } catch (e) {
        if (!cancelled) {
          setPollError(e instanceof VideoError ? e.code : "unknown");
          timer = setTimeout(poll, document.hidden ? 30000 : 15000);
        }
      }
    }
    void poll();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [drive, videoId, initialTime, refresh]);

  useEffect(() => {
    if (player.current && player.current.readyState >= 1 && Number.isFinite(initialTime)) {
      const end = player.current.duration;
      player.current.currentTime = Math.max(
        0,
        Number.isFinite(end) ? Math.min(initialTime, end) : initialTime,
      );
      setCurrent(player.current.currentTime);
    }
  }, [drive, videoId, initialTime]);

  const duration =
    mediaDuration > 0
      ? mediaDuration
      : video?.seconds && Number.isFinite(video.seconds) && video.seconds > 0
        ? video.seconds
        : 0;

  function seek(at: number) {
    if (player.current && Number.isFinite(at)) {
      const target = Math.max(0, duration ? Math.min(at, duration) : at);
      player.current.currentTime = target;
      setCurrent(target);
    }
  }
  function timeAt(event: MouseEvent<HTMLDivElement>) {
    const bounds = event.currentTarget.getBoundingClientRect();
    return (
      (Math.max(0, Math.min(bounds.width, event.clientX - bounds.left)) / bounds.width) * duration
    );
  }
  async function action(run: () => Promise<unknown>) {
    const key = identity.current;
    setBusy(true);
    setError("");
    try {
      await run();
      if (identity.current === key) setRefresh((n) => n + 1);
    } catch (e) {
      if (identity.current === key) setError(e instanceof VideoError ? e.code : "unknown");
    } finally {
      if (identity.current === key) setBusy(false);
    }
  }

  return (
    <section
      aria-label={tm("Video view")}
      className="space-y-3 p-3 text-[12px]"
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.stopPropagation();
          onClose();
        }
      }}
    >
      <div className="flex items-center justify-between gap-2">
        <h2 className="min-w-0 break-words text-[13px] font-semibold">
          {video?.name ?? tm("Video view")}
        </h2>
        <button type="button" className={`${button} shrink-0`} onClick={onClose} autoFocus>
          {tm(fromSearch ? "Back to results" : "Back to files")}
        </button>
      </div>
      {error && <p role="alert">{videoErrorText(error, tm)}</p>}
      {pollError && <p role="alert">{videoErrorText(pollError, tm)}</p>}
      {video && (
        <>
          <div className="grid gap-3 lg:grid-cols-2 lg:items-start">
            <video
              ref={player}
              className="max-h-[50vh] w-full bg-black"
              controls
              preload="metadata"
              src={videoMediaUrl(videoId, "stream")}
              onDurationChange={(e) => {
                const nextDuration = e.currentTarget.duration;
                setMediaDuration(
                  Number.isFinite(nextDuration) && nextDuration > 0 ? nextDuration : 0,
                );
              }}
              onLoadedMetadata={(e) => {
                const nextDuration = e.currentTarget.duration;
                if (Number.isFinite(initialTime)) {
                  const target = Math.max(
                    0,
                    Number.isFinite(nextDuration)
                      ? Math.min(initialTime, nextDuration)
                      : initialTime,
                  );
                  e.currentTarget.currentTime = target;
                  setCurrent(target);
                }
              }}
              onError={() => setError("playback")}
              onTimeUpdate={(e) => setCurrent(e.currentTarget.currentTime)}
            >
              {tm("Your browser cannot play this video.")}
            </video>
            <section className="max-h-[50vh] overflow-auto rounded border border-ink/20 p-2">
              <h3 className="font-semibold">{tm("Transcript")}</h3>
              {video.transcript === "off" && <p>{tm("Transcript was not requested.")}</p>}
              {video.transcript === "pending" && <p>{tm("Transcript is being prepared.")}</p>}
              {video.transcript === "none" && <p>{tm("No speech transcript is available.")}</p>}
              {video.transcript === "failed" && <p>{tm("Transcript preparation failed.")}</p>}
              {transcriptError && <p role="alert">{videoErrorText(transcriptError, tm)}</p>}
              <ol className="space-y-1">
                {segments.map((segment, i) => (
                  <li key={`${segment.start}-${i}`}>
                    <button
                      type="button"
                      className={`${button} w-full text-left ${current >= segment.start && current < segment.end ? "bg-ink/10 font-semibold" : ""}`}
                      aria-current={
                        current >= segment.start && current < segment.end ? "true" : undefined
                      }
                      onClick={() => seek(segment.start)}
                    >
                      {videoTime(segment.start, video.recorded_at)} · {segment.text}
                    </button>
                  </li>
                ))}
              </ol>
            </section>
          </div>
          <p>
            {videoStateText(video, tm)}{" "}
            {video.state === "analyzing" && `${Math.max(0, Math.min(100, video.progress || 0))}%`}
          </p>
          {video.reason && <p role="status">{videoErrorText(video.reason, tm)}</p>}
          {video.stale && (
            <p role="status">
              {tm("This analysis is outdated and is excluded from search until retried.")}
            </p>
          )}
          {writable && (video.state === "failed" || video.stale) && (
            <button
              type="button"
              className={button}
              disabled={busy}
              onClick={() => void action(() => videoRetry(drive, videoId))}
            >
              {tm("Retry analysis")}
            </button>
          )}
          <p>
            {tm("Elapsed / recording time")}: {videoTime(current, video.recorded_at)}
          </p>
          <details className="rounded border border-ink/20 p-2">
            <summary className="cursor-pointer font-semibold">
              {tm("Camera and recording time")}
            </summary>
            <div className="mt-2 space-y-2">
              {writable ? (
                <form
                  className="grid gap-2 sm:grid-cols-2"
                  onSubmit={(e) => {
                    e.preventDefault();
                    void action(() => videoMeta(drive, videoId, camera, recordedAt || null));
                  }}
                >
                  <label>
                    {tm("Camera")}
                    <input
                      className={field}
                      maxLength={100}
                      value={camera}
                      onChange={(e) => setCamera(e.target.value)}
                    />
                  </label>
                  <label>
                    {tm("Recording time")}
                    <input
                      className={field}
                      type="datetime-local"
                      step="1"
                      value={recordedAt}
                      onChange={(e) => setRecordedAt(e.target.value)}
                    />
                  </label>
                  <button type="submit" className={button} disabled={busy}>
                    {tm("Save metadata")}
                  </button>
                </form>
              ) : (
                <p>
                  {video.camera || "—"} · {video.recorded_at || "—"}
                </p>
              )}
            </div>
          </details>
          <section className="space-y-2 rounded border border-ink/20 p-2">
            <h3 className="font-semibold">{tm("Timeline and objects")}</h3>
            {duration > 0 ? (
              <>
                <input
                  type="range"
                  className="w-full cursor-pointer focus-visible:outline focus-visible:outline-2"
                  min={0}
                  max={duration}
                  step="any"
                  value={Math.min(Math.max(current, 0), duration)}
                  aria-label={tm("Seek video")}
                  aria-valuetext={videoTime(current, video.recorded_at)}
                  onChange={(e) => seek(Number(e.currentTarget.value))}
                />
                <div className="flex justify-between text-xs">
                  <span>{videoTime(0)}</span>
                  <span>{videoTime(duration)}</span>
                </div>
                {searchMoments.some((at) => Number.isFinite(at) && at >= 0 && at <= duration) && (
                  <div>
                    <p>{tm("Search moments")}</p>
                    <div
                      role="presentation"
                      className="relative my-1 h-6 cursor-pointer rounded bg-ink/10"
                      onClick={(event) => {
                        if (event.target !== event.currentTarget) return;
                        const at = timeAt(event);
                        const valid = searchMoments.filter(
                          (moment) => Number.isFinite(moment) && moment >= 0 && moment <= duration,
                        );
                        seek(
                          valid.reduce((best, moment) =>
                            Math.abs(moment - at) < Math.abs(best - at) ? moment : best,
                          ),
                        );
                      }}
                    >
                      {searchMoments.map((at, i) =>
                        Number.isFinite(at) && at >= 0 && at <= duration ? (
                          <button
                            key={`${at}-${i}`}
                            type="button"
                            className="pointer-events-none absolute top-0 h-full w-1 -translate-x-1/2 rounded bg-amber-500 focus-visible:z-10 focus-visible:outline focus-visible:outline-2"
                            style={{ left: `${(at / duration) * 100}%` }}
                            aria-label={tm("Search moment at {time}").replace(
                              "{time}",
                              videoTime(at, video.recorded_at),
                            )}
                            onClick={() => seek(at)}
                          />
                        ) : null,
                      )}
                      <span
                        aria-hidden="true"
                        className="pointer-events-none absolute inset-y-0 w-0.5 bg-red-600"
                        style={{
                          left: `${(Math.min(Math.max(current, 0), duration) / duration) * 100}%`,
                        }}
                      />
                    </div>
                  </div>
                )}
                {(video.labels ?? []).map((label, index) => (
                  <div key={`${label.label}-${index}`}>
                    <p className="break-words">
                      {objectNames[label.label] ? tm(objectNames[label.label]) : label.label} ·{" "}
                      {tm("At most {count} at the same time").replace(
                        "{count}",
                        String(label.max_at_once),
                      )}
                    </p>
                    <div
                      role="presentation"
                      className="relative my-1 h-6 cursor-pointer rounded bg-ink/10"
                      onClick={(event) => {
                        if (event.target === event.currentTarget) seek(timeAt(event));
                      }}
                    >
                      {label.spans.map(([start, end], i) => {
                        if (
                          !Number.isFinite(start) ||
                          !Number.isFinite(end) ||
                          end < start ||
                          end < 0 ||
                          start > duration
                        )
                          return null;
                        const left = (Math.max(0, start) / duration) * 100;
                        const right = (Math.min(duration, end) / duration) * 100;
                        return (
                          <button
                            key={`${start}-${end}-${i}`}
                            type="button"
                            className="pointer-events-none absolute top-0 h-full min-w-1 rounded bg-ink/60 focus-visible:z-10 focus-visible:outline focus-visible:outline-2"
                            style={{ left: `${left}%`, width: `${Math.max(0, right - left)}%` }}
                            aria-label={tm("Object interval: {label}, {start} to {end}")
                              .replace(
                                "{label}",
                                objectNames[label.label]
                                  ? tm(objectNames[label.label])
                                  : label.label,
                              )
                              .replace("{start}", videoTime(start, video.recorded_at))
                              .replace("{end}", videoTime(end, video.recorded_at))}
                            onClick={() => seek(start)}
                          />
                        );
                      })}
                      <span
                        aria-hidden="true"
                        className="pointer-events-none absolute inset-y-0 w-0.5 bg-red-600"
                        style={{
                          left: `${(Math.min(Math.max(current, 0), duration) / duration) * 100}%`,
                        }}
                      />
                    </div>
                  </div>
                ))}
              </>
            ) : (
              <p>{tm("Timeline is unavailable until the video duration is known.")}</p>
            )}
          </section>
          {video.transcript === "ready" && (
            <section className="rounded border border-ink/20 p-2">
              <h3 className="font-semibold">{tm("Summary")}</h3>
              {summaryError && <p role="alert">{videoErrorText(summaryError, tm)}</p>}
              {summary?.state === "running" && (
                <p role="status">{tm("Summary is being prepared.")}</p>
              )}
              {summary?.state === "failed" && (
                <p role="alert">{tm("Summary preparation failed.")}</p>
              )}
              {summary?.state === "ready" && (
                <>
                  <p className="whitespace-pre-wrap">{summary.text}</p>
                  <ul>
                    {summary.points.map((point, i) => (
                      <li key={`${point.at}-${i}`}>
                        <button type="button" className={button} onClick={() => seek(point.at)}>
                          {videoTime(point.at, video.recorded_at)} · {point.text}
                        </button>
                      </li>
                    ))}
                  </ul>
                </>
              )}
              {video.transcript === "ready" &&
                summary?.state !== "running" &&
                summary?.state !== "ready" && (
                  <button
                    type="button"
                    className={button}
                    disabled={busy}
                    onClick={() => void action(() => videoSummary(drive, videoId, true))}
                  >
                    {tm("Start summary")}
                  </button>
                )}
            </section>
          )}
        </>
      )}
    </section>
  );
}
