// Virus definitions on the overview page (Y1): download them through the AI Box
// (freshclam, when MATRIX_CLAMAV_ONLINE allows it) or upload the .cvd files
// brought from elsewhere. The AI Box's root service checks the ClamAV signature
// of every file and installs only newer ones; this page only asks for it.

import { useCallback, useEffect, useRef, useState } from "react";
import { CloudDownload, Trash2, Upload } from "lucide-react";

import {
  CLAMAV_FILES,
  discardClamavUploads,
  downloadClamavDefs,
  installClamavUploads,
  readClamavDefs,
  uploadClamavFile,
  type ClamavDefs,
  type ClamavFile,
} from "@/lib/auth/admin-client";
import { useLang } from "../i18n";
import { Button, Notice, errorText, fill } from "./ui";

const HOST_ERROR: Record<string, string> = {
  busy: "An update of the AI Box was being installed. Try again when it is finished.",
  unknown_request: "The request could not be read. Try again.",
  unreadable_request: "The request could not be read. Try again.",
  online_off: "Downloading definitions is switched off on this AI Box (MATRIX_CLAMAV_ONLINE).",
  downloaded_recently: "The definitions were downloaded less than an hour ago. Try again later.",
  download_failed: "The download failed.",
  upload_refused: "An uploaded file was refused: it is not a plain file or it is too large.",
  no_upload: "There is no uploaded file to install.",
  refused:
    "The files were refused: the ClamAV signature is not valid, a file is not the database its name says, or none is newer than the installed one.",
  install_failed: "The installation failed. The previous definitions stay in use.",
};

const POLL_MS = 3000;

function isoTime(value: string | null, lang: string): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString(lang);
}

export function VirusDefinitionsPanel({
  stale,
  onChanged,
}: {
  stale: boolean;
  onChanged: () => void;
}) {
  const { tm, lang } = useLang();
  const input = useRef<HTMLInputElement>(null);
  const [defs, setDefs] = useState<ClamavDefs | null>(null);
  const [busy, setBusy] = useState<"upload" | "download" | "install" | "discard" | null>(null);
  const [progress, setProgress] = useState<{ name: string; sent: number; total: number } | null>(
    null,
  );
  const [feedback, setFeedback] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const waiting = useRef(false);

  const load = useCallback(async () => {
    try {
      const next = await readClamavDefs();
      setDefs(next);
      const active = next.available && (!!next.pending || next.host.status === "running");
      if (waiting.current && !active) onChanged();
      waiting.current = active;
    } catch {
      setDefs(null);
    }
  }, [onChanged]);

  useEffect(() => {
    void load();
  }, [load]);

  const active = !!defs?.available && (!!defs.pending || defs.host.status === "running");
  useEffect(() => {
    if (!active) return;
    const timer = window.setInterval(() => void load(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [active, load]);

  if (!defs?.available) {
    return stale ? (
      <p className="mt-2 text-[11px] text-amber-800/90 dark:text-amber-100/90">
        {tm(
          "The virus definitions are old. Install the latest definitions with the update package (USB).",
        )}
      </p>
    ) : null;
  }
  const { host, pending, uploads } = defs;
  const ready = uploads.filter((u) => u.complete);

  async function run(kind: "download" | "install" | "discard", work: () => Promise<ClamavDefs>) {
    setBusy(kind);
    setFeedback(null);
    try {
      const next = await work();
      setDefs(next);
      waiting.current = next.available && (!!next.pending || next.host.status === "running");
    } catch (err) {
      setFeedback({ tone: "error", text: errorText(err, tm) });
    } finally {
      setBusy(null);
    }
  }

  async function upload(files: File[]) {
    const unknown = files.filter(
      (f) => !(CLAMAV_FILES as readonly string[]).includes(f.name.toLowerCase()),
    );
    if (unknown.length) {
      setFeedback({
        tone: "error",
        text: tm("Choose the files main.cvd, daily.cvd or bytecode.cvd (under these names)."),
      });
      return;
    }
    setBusy("upload");
    setFeedback(null);
    try {
      for (const file of files) {
        const name = file.name.toLowerCase() as ClamavFile;
        setProgress({ name, sent: 0, total: file.size });
        await uploadClamavFile(file, name, (sent) => setProgress({ name, sent, total: file.size }));
      }
      setFeedback({
        tone: "ok",
        text: tm("Uploaded. Install them to put them in use."),
      });
    } catch (err) {
      setFeedback({ tone: "error", text: errorText(err, tm) });
    } finally {
      setProgress(null);
      setBusy(null);
      await load();
    }
  }

  const statusText: Record<string, string> = {
    running: tm("in progress…"),
    updated: tm("installed"),
    up_to_date: tm("nothing newer: the installed definitions stay"),
    failed: tm("failed"),
  };
  const actionText: Record<string, string> = {
    download: tm("Download"),
    upload: tm("Uploaded files"),
  };
  const locked = !!busy || active;
  const files = CLAMAV_FILES.filter((name) => host.files[name] !== undefined);

  return (
    <div className="mt-3 space-y-2 border-t border-ink/10 pt-3 text-xs">
      {stale && (
        <p className="text-[11px] text-amber-800/90 dark:text-amber-100/90">
          {tm("The virus definitions are old. Update them here.")}
        </p>
      )}
      <p className="font-medium text-ink/80">{tm("Update the virus definitions")}</p>
      {files.length > 0 && (
        <p className="text-[11px] text-ink/60">
          {files.map((name) => `${name} ${host.files[name]}`).join(" · ")}
        </p>
      )}
      {host.status && host.action && (
        <p className="text-[11px] text-ink/60">
          {fill(tm("Last: {action}, {status} ({time}, {user})"), {
            action: actionText[host.action] ?? host.action,
            status: statusText[host.status] ?? host.status,
            time: isoTime(host.finished_at ?? host.at, lang),
            user: host.by ?? "—",
          })}
        </p>
      )}
      {host.status === "failed" && host.error && (
        <Notice tone="error">
          {HOST_ERROR[host.error] ? tm(HOST_ERROR[host.error]) : tm("The request failed.")}
          {host.detail ? ` ${host.detail}` : ""}
        </Notice>
      )}
      {pending && (
        <Notice tone="warn">
          {pending.stuck
            ? fill(
                tm(
                  "The request has waited {n} s. The definitions service of the AI Box may not run (vivesec-matrix-clamav-defs).",
                ),
                { n: pending.since_seconds },
              )
            : tm("The AI Box is working on the request…")}
        </Notice>
      )}
      <div className="flex flex-wrap gap-2">
        {host.online && (
          <Button
            kind="primary"
            busy={busy === "download"}
            disabled={locked}
            onClick={() => void run("download", downloadClamavDefs)}
          >
            <CloudDownload className="h-3.5 w-3.5" />
            {tm("Download now")}
          </Button>
        )}
        <input
          ref={input}
          type="file"
          multiple
          accept=".cvd"
          className="hidden"
          onChange={(e) => {
            const chosen = Array.from(e.target.files ?? []);
            e.target.value = "";
            if (chosen.length) void upload(chosen);
          }}
        />
        <Button busy={busy === "upload"} disabled={locked} onClick={() => input.current?.click()}>
          <Upload className="h-3.5 w-3.5" />
          {tm("Upload .cvd files")}
        </Button>
      </div>
      <p className="text-[11px] text-ink/50">
        {host.online
          ? tm(
              "Download fetches the signed files from database.clamav.net, at most once an hour. Without internet access, upload main.cvd, daily.cvd and bytecode.cvd (e.g. from another machine's freshclam).",
            )
          : tm(
              "This AI Box does not download definitions. Upload main.cvd, daily.cvd and bytecode.cvd (e.g. from another machine's freshclam).",
            )}
      </p>
      {progress && (
        <div>
          <p className="text-[11px] text-ink/60">
            {fill(tm("Uploading {name}: {p}%"), {
              name: progress.name,
              p: progress.total ? Math.floor((progress.sent / progress.total) * 100) : 100,
            })}
          </p>
          <div className="mt-1 h-1.5 overflow-hidden rounded bg-ink/10">
            <div
              className="h-full bg-emerald-500"
              style={{
                width: `${progress.total ? (progress.sent / progress.total) * 100 : 100}%`,
              }}
            />
          </div>
        </div>
      )}
      {uploads.length > 0 && (
        <div className="rounded-lg border border-ink/10 p-2">
          {uploads.map((u) => (
            <p key={u.name} className="text-[11px] text-ink/70">
              {u.complete
                ? fill(tm("{name}: version {v}, built {b} (checked when installed)"), {
                    name: u.name,
                    v: u.version ?? "?",
                    b: u.build ?? "?",
                  })
                : fill(tm("{name}: incomplete ({mb} MB)"), {
                    name: u.name,
                    mb: (u.size / 1048576).toFixed(1),
                  })}
            </p>
          ))}
          <div className="mt-2 flex flex-wrap gap-2">
            <Button
              kind="primary"
              busy={busy === "install"}
              disabled={locked || ready.length === 0}
              onClick={() => void run("install", installClamavUploads)}
            >
              {tm("Install the uploaded files")}
            </Button>
            <Button
              kind="danger"
              busy={busy === "discard"}
              disabled={locked}
              onClick={() => void run("discard", discardClamavUploads)}
            >
              <Trash2 className="h-3.5 w-3.5" />
              {tm("Remove")}
            </Button>
          </div>
        </div>
      )}
      {feedback && <Notice tone={feedback.tone}>{feedback.text}</Notice>}
    </div>
  );
}
