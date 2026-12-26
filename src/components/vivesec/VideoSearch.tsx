import { useEffect, useRef, useState } from "react";
import {
  VideoError,
  videoErrorText,
  videoMediaUrl,
  videoSearch,
  videoTime,
  type VideoHit,
  type VideoSearchResult,
} from "@/lib/rag/video-client";
import { useLang } from "./i18n";

const button =
  "rounded border border-ink/30 px-3 py-1 focus-visible:outline focus-visible:outline-2";

export function VideoSearch({
  drive,
  path,
  active,
  onOpen,
  onPurposeRequired,
}: {
  drive: string;
  path: string;
  active: boolean;
  onOpen: (id: string, at: number, moments: number[]) => void;
  onPurposeRequired: (code: string) => void;
}) {
  const { tm } = useLang();
  const [query, setQuery] = useState("");
  const [folder, setFolder] = useState<"current" | "all">("current");
  const [source, setSource] = useState<"both" | "image" | "speech">("both");
  const [resultSource, setResultSource] = useState<"both" | "image" | "speech">("both");
  const [result, setResult] = useState<VideoSearchResult | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const request = useRef(0);
  const lastHit = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    const requestRef = request;
    setFolder("current");
    setResult(null);
    setError("");
    setBusy(false);
    requestRef.current++;
    return () => {
      requestRef.current++;
    };
  }, [drive, path]);

  useEffect(() => {
    if (active) lastHit.current?.focus({ preventScroll: true });
  }, [active]);

  async function search() {
    const serial = ++request.current;
    setBusy(true);
    setError("");
    setResult(null);
    try {
      const data = await videoSearch(
        drive,
        query.trim(),
        folder === "current" ? path : undefined,
        source === "both" ? ["image", "speech"] : [source],
      );
      if (request.current === serial) {
        setResultSource(source);
        setResult(data);
      }
    } catch (e) {
      if (request.current === serial) {
        if (
          e instanceof VideoError &&
          (e.status === 428 || /purpose_(required|invalid)|case_numbering_off/.test(e.code))
        ) {
          setError("purpose_required");
          onPurposeRequired(e.code);
        } else {
          setError(e instanceof VideoError ? e.code : "unknown");
        }
      }
    } finally {
      if (request.current === serial) setBusy(false);
    }
  }

  function hits(items: VideoHit[], kind: "image" | "speech") {
    return (
      <ol className="space-y-2">
        {items.map((hit, index) => {
          const at = kind === "image" ? (hit.at ?? hit.start) : hit.start;
          const thumb = hit.thumb === undefined ? "" : videoMediaUrl(hit.id, hit.thumb);
          return (
            <li key={`${hit.id}-${at}-${index}`}>
              <button
                type="button"
                className={`${button} flex w-full items-start gap-3 text-left`}
                onClick={(event) => {
                  lastHit.current = event.currentTarget;
                  const moments = [
                    ...(result?.image ?? [])
                      .filter((item) => item.id === hit.id)
                      .map((item) => item.at ?? item.start),
                    ...(result?.speech ?? [])
                      .filter((item) => item.id === hit.id)
                      .map((item) => item.start),
                  ];
                  onOpen(hit.id, at, moments);
                }}
              >
                {thumb && (
                  <img
                    src={thumb}
                    alt=""
                    className="h-16 w-24 shrink-0 bg-ink/5 object-contain"
                    loading="lazy"
                  />
                )}
                <span className="min-w-0">
                  <strong className="block break-words">{hit.name}</strong>
                  <span className="my-1 inline-block rounded-full bg-ink/10 px-2 py-0.5 text-[10px]">
                    {tm(kind === "image" ? "Picture" : "Speech")}
                  </span>
                  {hit.camera && <span className="block">{hit.camera}</span>}
                  <span className="block">{videoTime(at, hit.recorded_at)}</span>
                  {hit.text && <span className="block break-words">{hit.text}</span>}
                </span>
              </button>
            </li>
          );
        })}
      </ol>
    );
  }

  return (
    <section aria-label={tm("Video search")} className="space-y-3 p-3 text-[12px]">
      <h2 className="text-[13px] font-semibold">{tm("Video search")}</h2>
      <form
        className="grid gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          void search();
        }}
      >
        <label>
          {tm("Search query")}
          <input
            autoFocus
            className="w-full rounded border border-ink/30 bg-transparent px-2 py-1"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            required
            maxLength={300}
          />
        </label>
        <label>
          {tm("Search folder")}
          <select
            className="w-full rounded border border-ink/30 bg-transparent px-2 py-1"
            value={folder}
            onChange={(e) => setFolder(e.target.value === "all" ? "all" : "current")}
          >
            <option value="current">
              {tm("This folder ({name}) and below").replace(
                "{name}",
                path.replace(/\/+$/, "").split("/").pop() || path,
              )}
            </option>
            <option value="all">{tm("All my rooms")}</option>
          </select>
        </label>
        <label>
          {tm("Search in")}
          <select
            className="w-full rounded border border-ink/30 bg-transparent px-2 py-1"
            value={source}
            onChange={(e) => setSource(e.target.value as typeof source)}
          >
            <option value="both">{tm("Picture and speech")}</option>
            <option value="image">{tm("Picture")}</option>
            <option value="speech">{tm("Speech")}</option>
          </select>
        </label>
        <button className={button} type="submit" disabled={busy || !query.trim()}>
          {tm("Search videos")}
        </button>
      </form>
      {busy && <p role="status">{tm("Searching videos…")}</p>}
      {error && <p role="alert">{videoErrorText(error, tm)}</p>}
      {result && (
        <>
          <p>{tm("Best matches first; check them in the recording.")}</p>
          {result.not_ready > 0 && (
            <p role="status">
              {tm("{count} videos were not ready for search.").replace(
                "{count}",
                String(result.not_ready),
              )}
            </p>
          )}
          {result.image.length === 0 && result.speech.length === 0 && (
            <p>{tm("No matches returned for this search.")}</p>
          )}
          {resultSource !== "speech" && (
            <section>
              <h3 className="font-semibold">{tm("Picture matches")}</h3>
              {hits(result.image, "image")}
            </section>
          )}
          {resultSource !== "image" && (
            <section>
              <h3 className="font-semibold">{tm("Speech matches")}</h3>
              {hits(result.speech, "speech")}
            </section>
          )}
        </>
      )}
    </section>
  );
}
