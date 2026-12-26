// Reindexing a drive (AG8): the administrator sends one drive's files through the
// index again (new, changed and removed ones, also those in an excluded folder).
// The box does the work in the background, one run per drive; this card shows
// the state and, while a run is on, its progress.

import { useCallback, useEffect, useRef, useState } from "react";
import { DatabaseZap, RefreshCw } from "lucide-react";

import {
  AdminError,
  listReindexDrives,
  startReindex,
  type ReindexDrive,
  type ReindexRun,
} from "@/lib/auth/admin-client";
import { useLang } from "../i18n";
import { Badge, Button, Card, Dialog, Notice, errorText, fill } from "./ui";

const POLL_MS = 2000;

const RUN_TEXT: Record<ReindexRun["status"], string> = {
  queued: "Waiting for its turn",
  running: "Reindexing",
  done: "Reindexed",
  failed: "Reindexing failed",
  cancelled: "Reindexing cancelled",
};

const REASON_TEXT: Record<string, string> = {
  already_running: "This drive is already being reindexed.",
  no_channel: "The ViVeSecBox is not connected, so its files cannot be read.",
  no_box_user:
    "This account is not linked to a ViVeSecBox user, so the files of the drive cannot be read.",
  busy: "The AI Box is busy with other background work. Try again in a moment.",
  "storage locked": "The storage is locked, so nothing can be indexed now.",
  storage_locked: "The storage is locked, so nothing can be indexed now.",
  "unknown drive": "The drive was not found.",
  error: "The reindexing failed. The event log has the details.",
};

function reasonText(code: string | null | undefined, tm: (key: string) => string): string {
  return code && REASON_TEXT[code] ? tm(REASON_TEXT[code]) : "";
}

const active = (run: ReindexRun | null) => run?.status === "queued" || run?.status === "running";

export function ReindexCard() {
  const { tm } = useLang();
  const [drives, setDrives] = useState<ReindexDrive[] | null>(null);
  const [channel, setChannel] = useState<boolean | null>(null);
  const [loading, setLoading] = useState(false);
  const [starting, setStarting] = useState(false);
  const [confirm, setConfirm] = useState<ReindexDrive | null>(null);
  const [error, setError] = useState("");
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const load = useCallback(
    async (quiet = false) => {
      if (!quiet) setLoading(true);
      try {
        const answer = await listReindexDrives();
        setDrives(answer.drives);
        setChannel(answer.channel);
        if (!quiet) setError("");
      } catch (err) {
        if (!quiet) setError(errorText(err, tm));
      } finally {
        if (!quiet) setLoading(false);
      }
    },
    [tm],
  );

  useEffect(() => {
    void load();
  }, [load]);

  const running = drives?.some((d) => active(d.run)) ?? false;
  useEffect(() => {
    if (!running) return;
    timer.current = setTimeout(() => void load(true), POLL_MS);
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, [running, drives, load]);

  async function start(target: ReindexDrive) {
    setStarting(true);
    setError("");
    try {
      await startReindex(target.drive);
      setConfirm(null);
      await load(true);
    } catch (err) {
      setConfirm(null);
      const known = err instanceof AdminError ? reasonText(err.code, tm) : "";
      setError(known || errorText(err, tm));
      await load(true);
    } finally {
      setStarting(false);
    }
  }

  return (
    <Card
      title={tm("Reindex drives")}
      icon={<DatabaseZap className="h-4 w-4" />}
      actions={
        <Button busy={loading} onClick={() => void load()}>
          <RefreshCw className="h-3.5 w-3.5" />
          {tm("Refresh")}
        </Button>
      }
    >
      <p className="mb-3 text-[11px] leading-relaxed text-ink/50">
        {tm(
          "Sends the files of a drive through the index again: new and changed files are read, files that are gone are removed. Use it when a document does not seem to be up to date. It runs in the background and questions are answered first.",
        )}
      </p>
      {error && <Notice tone="error">{error}</Notice>}
      {channel === false && (
        <div className="mt-2">
          <Notice tone="warn">{tm(REASON_TEXT.no_channel)}</Notice>
        </div>
      )}
      <div className="mt-3 space-y-2">
        {drives?.length === 0 && (
          <p className="text-xs text-ink/50">{tm("There are no drives to reindex yet.")}</p>
        )}
        {drives?.map((d) => (
          <DriveRow
            key={d.drive}
            drive={d}
            disabled={active(d.run) || starting || (d.kind === "box" && channel === false)}
            onStart={() => setConfirm(d)}
          />
        ))}
      </div>
      {confirm && (
        <Dialog
          title={fill(tm("Reindex the drive {name}?"), { name: confirm.name })}
          onClose={() => setConfirm(null)}
          footer={
            <>
              <Button onClick={() => setConfirm(null)}>{tm("Cancel")}</Button>
              <Button kind="primary" busy={starting} onClick={() => void start(confirm)}>
                {tm("Start reindexing")}
              </Button>
            </>
          }
        >
          <p className="text-xs leading-relaxed text-ink/80">
            {tm(
              "Every file of the drive is read and indexed again, in the background. For a large drive this can take a long time; the drive stays searchable meanwhile.",
            )}
          </p>
        </Dialog>
      )}
    </Card>
  );
}

function DriveRow({
  drive,
  disabled,
  onStart,
}: {
  drive: ReindexDrive;
  disabled: boolean;
  onStart: () => void;
}) {
  const { tm } = useLang();
  const run = drive.run;
  const tone =
    run?.status === "failed"
      ? "bad"
      : run?.status === "done"
        ? "ok"
        : active(run)
          ? "accent"
          : "neutral";
  const reason = run?.status === "failed" ? reasonText(run.error, tm) : "";
  return (
    <div className="rounded-xl border border-ink/10 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm font-medium">{drive.name}</span>
        <Badge>{tm(drive.kind === "box" ? "ViVeSecBox drive" : "Room on this box")}</Badge>
        <span className="text-[11px] text-ink/50">
          {fill(tm("{n} file(s)"), { n: drive.files })}
        </span>
        {run && <Badge tone={tone}>{tm(RUN_TEXT[run.status])}</Badge>}
        <div className="ml-auto">
          <Button disabled={disabled} onClick={onStart}>
            <DatabaseZap className="h-3.5 w-3.5" />
            {tm("Reindex")}
          </Button>
        </div>
      </div>
      {run && run.status !== "queued" && (
        <div className="mt-2 space-y-1 text-[11px] text-ink/65">
          {run.status === "running" && (
            <div
              className="h-1.5 overflow-hidden rounded-full bg-ink/10"
              role="progressbar"
              aria-valuemin={0}
              aria-valuemax={run.total}
              aria-valuenow={run.processed}
            >
              <div
                className="h-full bg-[#8C49E9] transition-all"
                style={{
                  width: `${run.total ? Math.round((run.processed / run.total) * 100) : 0}%`,
                }}
              />
            </div>
          )}
          <div>
            {fill(tm("{done} of {total} files"), { done: run.processed, total: run.total })}
            {" · "}
            {fill(tm("{indexed} indexed, {skipped} skipped, {removed} removed, {failed} failed"), {
              indexed: run.indexed,
              skipped: run.skipped,
              removed: run.removed,
              failed: run.failed,
            })}
          </div>
          {!active(run) && run.metrics && (
            <div className="space-y-0.5 border-t border-ink/10 pt-1">
              <div>
                {fill(tm("Total reindex time: {seconds} s"), {
                  seconds: run.metrics.total_seconds.toFixed(1),
                })}
              </div>
              {run.metrics.fetch_seconds > 0 && (
                <div>
                  {fill(tm("ViVeSecBox fetch: {total} s total, {max} s max"), {
                    total: run.metrics.fetch_seconds.toFixed(1),
                    max: run.metrics.fetch_max_seconds.toFixed(1),
                  })}
                </div>
              )}
              <div>
                {fill(
                  tm(
                    "RAG ingest: {total} s total, {max} s max; extraction {extract} s, embedding {embed} s",
                  ),
                  {
                    total: run.metrics.rag_seconds.toFixed(1),
                    max: run.metrics.rag_max_seconds.toFixed(1),
                    extract: run.metrics.extraction_seconds.toFixed(1),
                    embed: run.metrics.embedding_seconds.toFixed(1),
                  },
                )}
              </div>
              <div>
                {fill(tm("{chunks} chunks, {calls} embedding calls"), {
                  chunks: run.metrics.chunks,
                  calls: run.metrics.embed_calls,
                })}
              </div>
              {run.metrics.slow_fetches.length > 0 && (
                <div>
                  {fill(tm("Slowest ViVeSecBox fetches: {files}"), {
                    files: run.metrics.slow_fetches
                      .map((item) => `${item.path} (${item.seconds.toFixed(1)} s)`)
                      .join(", "),
                  })}
                </div>
              )}
            </div>
          )}
          {reason && <div className="text-rose-700 dark:text-rose-200">{reason}</div>}
          {run.errors.length > 0 && (
            <ul className="space-y-0.5 text-rose-700 dark:text-rose-200">
              {run.errors.map((e) => (
                <li key={e.path} className="break-all">
                  {e.path.startsWith(drive.drive) ? e.path.slice(drive.drive.length + 1) : e.path}:{" "}
                  {e.error}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
