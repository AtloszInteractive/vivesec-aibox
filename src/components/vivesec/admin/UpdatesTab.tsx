// Updates of a Matrix box (E07): what the host updater offers, the
// administrator's approval and the way back. The adapter only passes the
// updater's state on and writes the request (adapter/updates.py); installing
// happens on the host, and the services restart meanwhile, so this page keeps
// polling and treats a lost connection during an installation as expected.
// There is no refresh button: the tab loads when it is opened (opening it again
// reloads it, also after an error) and polls while something is under way. One
// release updates every instance of the box (the Matrix and the Office AI): the
// updater names the further ones in `instances`, and the page says so.

import { useCallback, useEffect, useRef, useState } from "react";
import { History, RotateCcw, Search, ShieldAlert, Download } from "lucide-react";

import {
  AdminError,
  checkUpdate,
  installUpdate,
  readUpdate,
  rollbackUpdate,
  uploadLicense,
  type UpdateState,
  type UpdateStep,
} from "@/lib/auth/admin-client";
import { useLang, type Lang } from "../i18n";
import { Badge, Button, Card, Checkbox, Dialog, Notice, errorText, fill, formatTime } from "./ui";

const POLL_MS = 5_000;
// A "check now" is followed until the updater records the check, at most this long.
const CHECK_WAIT_MS = 120_000;
const ACTIVE = new Set(["downloading", "installing", "rolling_back"]);
const NO_CHECK = new Set(["off", "installing", "rolling_back"]);

const STEP_TEXT: Record<UpdateStep, string> = {
  verify: "Checking the downloaded files",
  snapshot: "Copying the data aside",
  load: "Loading the new version",
  kit: "Unpacking the installer",
  install: "Starting the services",
  data: "Putting the data copy back",
};

const NOTE_LANG: Record<Lang, "en" | "hu" | "da" | "de"> = {
  EN: "en",
  HU: "hu",
  DA: "da",
  DE: "de",
};

const LICENSE_TEXT: Record<string, string> = {
  valid: "Valid",
  grace: "Grace period",
  expired: "Expired",
  not_yet_valid: "Not yet valid",
  invalid: "Invalid",
  missing: "Missing",
  ok: "Licence accepted",
  invalid_document: "Invalid licence document",
  invalid_json: "Invalid licence JSON",
  invalid_signature: "Invalid licence signature",
  untrusted_key: "Untrusted signing key",
  invalid_format: "Unknown licence format",
  invalid_upload: "Invalid licence upload",
  write_failed: "Licence could not be saved",
  check_start_failed: "Licence accepted, but the update check could not be started.",
  product_missing: "Licence does not cover this product",
  machine_mismatch: "Licence does not match this AI Box",
  unreadable: "Licence cannot be read",
  too_large: "Licence is too large",
};

async function copyMachineId(value: string) {
  try {
    if (navigator.clipboard) {
      await navigator.clipboard.writeText(value);
      return;
    }
  } catch {
    // Embedded frames may not have clipboard permission.
  }
  const field = document.createElement("textarea");
  field.value = value;
  field.style.position = "fixed";
  field.style.opacity = "0";
  document.body.appendChild(field);
  field.select();
  document.execCommand("copy");
  field.remove();
}

const seconds = (iso: string | null | undefined) => (iso ? Date.parse(iso) / 1000 : null);

export function UpdatesTab() {
  const { tm, lang } = useLang();
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [state, setState] = useState<UpdateState | null>(null);
  const [error, setError] = useState("");
  const [restarting, setRestarting] = useState(false);
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState<"install" | "rollback" | null>(null);
  const [restoreData, setRestoreData] = useState(false);
  // The last check time when "check now" was asked, until it changes.
  const [checking, setChecking] = useState<{ from: string | null } | null>(null);
  const [uploading, setUploading] = useState<{
    from: string | null;
    checkedAt: string | null;
  } | null>(null);
  const last = useRef<UpdateState | null>(null);
  const licenseInput = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    try {
      const res = await readUpdate();
      setEnabled(res.enabled);
      setState(res.update);
      last.current = res.update;
      setError("");
      setRestarting(false);
    } catch (err) {
      // While the new version starts, the adapter itself is replaced.
      const during = last.current && (ACTIVE.has(last.current.status) || last.current.pending);
      // The frame socket may drop the body of the restarting box's refusal (refused).
      if (
        during &&
        err instanceof AdminError &&
        (err.code === "network" || err.code === "refused" || err.status >= 500)
      ) {
        setRestarting(true);
      } else {
        setError(errorText(err, tm));
      }
    }
  }, [tm]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (checking && state && state.checked_at !== checking.from) setChecking(null);
  }, [checking, state]);
  useEffect(() => {
    if (!checking) return;
    const timer = window.setTimeout(() => setChecking(null), CHECK_WAIT_MS);
    return () => window.clearTimeout(timer);
  }, [checking]);

  useEffect(() => {
    if (uploading && state?.license_upload?.id && state.license_upload.id !== uploading.from) {
      if (state.license_upload.accepted && state.license_upload.reason === "ok")
        setChecking({ from: uploading.checkedAt });
      setUploading(null);
    }
  }, [uploading, state]);
  useEffect(() => {
    if (!uploading) return;
    const timer = window.setTimeout(() => setUploading(null), CHECK_WAIT_MS);
    return () => window.clearTimeout(timer);
  }, [uploading]);

  const polling =
    restarting ||
    checking !== null ||
    uploading !== null ||
    (state !== null && (ACTIVE.has(state.status) || state.pending !== null));
  useEffect(() => {
    if (!polling) return;
    const timer = window.setInterval(() => void load(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [polling, load]);

  const act = async (action: () => Promise<{ update: UpdateState }>) => {
    setBusy(true);
    setError("");
    try {
      const res = await action();
      setState(res.update);
      last.current = res.update;
      setConfirm(null);
      return true;
    } catch (err) {
      setError(errorText(err, tm));
      return false;
    } finally {
      setBusy(false);
    }
  };

  const sendLicense = async (file: File) => {
    if (file.size > 256 * 1024) {
      setError(tm("Licence is too large"));
      return;
    }
    const bytes = new Uint8Array(await file.arrayBuffer());
    let binary = "";
    for (let i = 0; i < bytes.length; i += 8192)
      binary += String.fromCharCode(...bytes.subarray(i, i + 8192));
    const from = state?.license_upload?.id ?? null;
    const checkedAt = state?.checked_at ?? null;
    if (await act(() => uploadLicense(btoa(binary)))) setUploading({ from, checkedAt });
  };

  const checkNow = async () => {
    const from = state?.checked_at ?? null;
    if (await act(checkUpdate)) setChecking({ from });
  };
  const canCheck =
    state !== null &&
    !NO_CHECK.has(state.status) &&
    !state.interrupted &&
    !state.pending &&
    !checking;

  const available = state?.available ?? null;
  const notes = available
    ? (available.notes[NOTE_LANG[lang]] ??
      available.notes.en ??
      Object.values(available.notes)[0] ??
      "")
    : "";
  const sizeMb = available?.download_bytes
    ? Math.max(1, Math.round(available.download_bytes / 1e6))
    : null;
  const canInstall =
    state !== null &&
    available !== null &&
    (state.status === "ready" || state.status === "failed") &&
    (!state.license?.required || ["valid", "grace"].includes(state.license.state)) &&
    !state.interrupted &&
    !state.pending;
  // After a failed installation the previous version runs again: going back once
  // more is for the data copy only (or a box that is broken or was interrupted).
  const onlyData =
    state !== null &&
    state.last !== null &&
    state.installed === state.last.previous &&
    state.status !== "broken" &&
    !state.interrupted;
  const canRollBack =
    state !== null &&
    state.last !== null &&
    (state.status === "current" ||
      state.status === "failed" ||
      state.status === "broken" ||
      state.status === "blocked") &&
    !state.pending &&
    (!onlyData || state.last.data_copy);

  return (
    <div className="space-y-4">
      <Card
        title={tm("Updates")}
        icon={<Download className="h-4 w-4" />}
        actions={
          state !== null && (
            <Button busy={busy} disabled={!canCheck} onClick={() => void checkNow()}>
              <Search className="h-3.5 w-3.5" />
              {tm("Check for updates")}
            </Button>
          )
        }
      >
        {error && <Notice tone="error">{error}</Notice>}
        {restarting && (
          <Notice tone="warn">
            {tm("The AI Box is restarting with the new version. This page refreshes by itself.")}
          </Notice>
        )}
        {enabled === false && (
          <p className="text-xs text-ink/60">{tm("Updates are not set up on this AI Box.")}</p>
        )}
        {(state?.instances?.length ?? 0) > 0 && (
          <div className="mb-4">
            <Notice tone="warn">
              {tm(
                "An update installs the Matrix AI and the Office AI together; both restart while it runs.",
              )}
            </Notice>
          </div>
        )}
        {state && (
          <div className="space-y-3 text-xs">
            <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1">
              <dt className="text-ink/50">{tm("Installed version")}</dt>
              <dd className="font-mono text-ink/90">{state.installed ?? "—"}</dd>
              <dt className="text-ink/50">{tm("Channel")}</dt>
              <dd className="text-ink/80">{state.channel ?? "—"}</dd>
              <dt className="text-ink/50">{tm("Last check")}</dt>
              <dd className="text-ink/80">{formatTime(seconds(state.checked_at), lang)}</dd>
            </dl>

            {state.status === "current" && !state.pending && (
              <Notice tone="ok">{tm("Up to date.")}</Notice>
            )}
            {(state.status === "off" || state.status === "never") && (
              <Notice tone="warn">{tm("Update checks are off on this AI Box.")}</Notice>
            )}
            {state.status === "error" && (
              <Notice tone="warn">
                {tm("The last update check failed. It is retried automatically.")}
              </Notice>
            )}
            {state.status === "downloading" && available && (
              <Notice tone="ok">
                {fill(tm("Downloading version {v}…"), { v: available.version })}
              </Notice>
            )}
            {state.status === "blocked" && available && state.blocked_reason !== "license" && (
              <Notice tone="warn">
                {fill(tm("Version {v} needs version {min} installed first."), {
                  v: available.version,
                  min: available.min_from ?? "–",
                })}
              </Notice>
            )}
            {state.status === "blocked" &&
              available &&
              state.blocked_reason === "license" &&
              (!state.license || !["valid", "grace"].includes(state.license.state)) && (
                <Notice tone="warn">
                  {fill(tm("Version {v} requires a usable licence."), { v: available.version })}
                </Notice>
              )}
            {state.status === "installing" && (
              <Notice tone="warn">
                {fill(tm("Installing: {step}"), { step: tm(STEP_TEXT[state.step ?? "verify"]) })}
              </Notice>
            )}
            {state.status === "rolling_back" && (
              <Notice tone="warn">
                {fill(tm("Going back to the previous version: {step}"), {
                  step: tm(STEP_TEXT[state.step ?? "install"]),
                })}
              </Notice>
            )}
            {state.status === "failed" && !state.interrupted && (
              <Notice tone="error">
                {tm("The update failed; the previous version runs again.")}
              </Notice>
            )}
            {state.interrupted && (
              <Notice tone="error">
                {tm(
                  "The last installation was interrupted. Go back to the previous version or install again.",
                )}
              </Notice>
            )}
            {state.status === "broken" && (
              <Notice tone="error">
                {tm(
                  "The AI Box needs attention: the previous version did not start either. Contact support.",
                )}
              </Notice>
            )}
            {checking && !state.pending && state.status !== "downloading" && (
              <Notice tone="ok">{tm("Checking for updates…")}</Notice>
            )}
            {state.pending && (
              <Notice tone={state.pending.stuck ? "error" : "warn"}>
                {state.pending.stuck
                  ? tm(
                      "The updater has not picked up the request. Check that the update service runs on the AI Box.",
                    )
                  : tm("Waiting for the updater…")}
              </Notice>
            )}
            {state.error &&
              (state.status === "failed" ||
                state.status === "broken" ||
                state.status === "error") && (
                <p className="break-all font-mono text-[11px] text-ink/45">{state.error}</p>
              )}

            {available && (state.status === "ready" || state.status === "failed") && (
              <div className="space-y-2 rounded-xl border border-ink/10 bg-ink/[0.03] p-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-semibold">
                    {fill(tm("Version {v} is ready to install."), { v: available.version })}
                  </span>
                  {available.security && (
                    <Badge tone="bad">
                      <ShieldAlert className="mr-1 h-3 w-3" />
                      {tm("Security update")}
                    </Badge>
                  )}
                </div>
                {notes && (
                  <div>
                    <div className="mb-1 text-[11px] text-ink/50">{tm("Release notes")}</div>
                    <p className="whitespace-pre-line text-ink/80">{notes}</p>
                  </div>
                )}
                {sizeMb !== null && (
                  <p className="text-ink/50">{fill(tm("Download size: {n} MB"), { n: sizeMb })}</p>
                )}
                {available.data_copy && (
                  <Notice tone="warn">
                    {tm(
                      "Before installing, the data is copied aside, because this version changes how it is stored.",
                    )}
                  </Notice>
                )}
                {available.reindex && (
                  <Notice tone="warn">
                    {tm(
                      "The search index is rebuilt after installing; until then answers may be incomplete.",
                    )}
                  </Notice>
                )}
                <Button kind="primary" disabled={!canInstall} onClick={() => setConfirm("install")}>
                  {tm("Install now")}
                </Button>
              </div>
            )}

            {canRollBack && state.last && (
              <div className="flex flex-wrap items-center gap-2 border-t border-ink/10 pt-3">
                <Button kind="danger" onClick={() => setConfirm("rollback")}>
                  <RotateCcw className="h-3.5 w-3.5" />
                  {tm("Back to the previous version")}
                </Button>
                <span className="text-ink/50">
                  {fill(tm("Last update: {v}, before it: {prev}"), {
                    v: state.last.version,
                    prev: state.last.previous ?? "–",
                  })}
                </span>
              </div>
            )}
          </div>
        )}
      </Card>

      {state?.license && (state.license.required || state.license.state !== "missing") && (
        <Card title={tm("Product licence")}>
          <div className="space-y-3 text-xs">
            {state.license.required && !["valid", "grace"].includes(state.license.state) && (
              <Notice tone="warn">
                {tm(
                  "The AI Box keeps working but receives no updates without a usable licence, including security updates.",
                )}
              </Notice>
            )}
            {state.license.state === "grace" && state.license.grace_until && (
              <Notice tone="warn">
                {fill(tm("Licence grace period ends on {date}."), {
                  date: state.license.grace_until,
                })}
              </Notice>
            )}
            <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1">
              <dt>{tm("State")}</dt>
              <dd>
                {tm(LICENSE_TEXT[state.license.state] ?? "Invalid")}
                {state.license.state === "invalid" &&
                  `: ${tm(LICENSE_TEXT[state.license.reason] ?? "Invalid licence document")}`}
              </dd>
              <dt>{tm("Holder")}</dt>
              <dd>{state.license.licensee || "–"}</dd>
              <dt>{tm("Expiry")}</dt>
              <dd>{state.license.expires ?? tm("No expiry")}</dd>
              {state.license.grace_until && (
                <>
                  <dt>{tm("Grace until")}</dt>
                  <dd>{state.license.grace_until}</dd>
                </>
              )}
              <dt>{tm("Machine IDs")}</dt>
              <dd className="space-y-1">
                {state.license.machine_ids.map((id) => (
                  <div key={id} className="flex items-center gap-2">
                    <span className="break-all font-mono">{id}</span>
                    <Button onClick={() => void copyMachineId(id)}>{tm("Copy")}</Button>
                  </div>
                ))}
              </dd>
            </dl>
            {uploading && <Notice tone="warn">{tm("Waiting for the updater…")}</Notice>}
            {state.license_upload && !state.pending && !uploading && (
              <Notice
                tone={
                  !state.license_upload.accepted
                    ? "error"
                    : state.license_upload.reason === "check_start_failed"
                      ? "warn"
                      : "ok"
                }
              >
                {tm(LICENSE_TEXT[state.license_upload.reason] ?? "Invalid licence document")}
              </Notice>
            )}
            <input
              ref={licenseInput}
              type="file"
              accept=".json,application/json"
              className="hidden"
              onChange={(event) => {
                const file = event.target.files?.[0];
                event.target.value = "";
                if (file) void sendLicense(file);
              }}
            />
            <Button
              disabled={busy || !!state.pending || !!uploading}
              onClick={() => licenseInput.current?.click()}
            >
              {tm("Upload licence")}
            </Button>
          </div>
        </Card>
      )}

      {state && state.history.length > 0 && (
        <Card title={tm("History")} icon={<History className="h-4 w-4" />}>
          <table className="w-full text-left text-xs">
            <tbody>
              {state.history.map((item, index) => (
                <tr key={`${item.at}-${index}`} className="border-b border-ink/5">
                  <td className="whitespace-nowrap py-1.5 pr-3 text-ink/60">
                    {formatTime(seconds(item.at), lang)}
                  </td>
                  <td className="py-1.5 pr-3 font-mono text-ink/85">{item.version ?? "—"}</td>
                  <td className="py-1.5 text-ink/80">
                    {item.result === "installed"
                      ? tm("Installed")
                      : item.data_restored
                        ? tm("Rolled back, data restored")
                        : tm("Rolled back")}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}

      {confirm === "install" && available && (
        <Dialog
          title={fill(tm("Install version {v}?"), { v: available.version })}
          onClose={() => setConfirm(null)}
          footer={
            <>
              <Button onClick={() => setConfirm(null)}>{tm("Cancel")}</Button>
              <Button
                kind="primary"
                busy={busy}
                onClick={() => void act(() => installUpdate(available.version))}
              >
                {tm("Install now")}
              </Button>
            </>
          }
        >
          <p className="text-xs text-ink/80">
            {tm(
              "The AI Box is unavailable for a few minutes while the new version starts. If it does not start, the previous version comes back automatically.",
            )}
          </p>
        </Dialog>
      )}

      {confirm === "rollback" && state?.last && (
        <Dialog
          title={fill(tm("Go back to version {v}?"), { v: state.last.previous ?? "–" })}
          onClose={() => setConfirm(null)}
          footer={
            <>
              <Button onClick={() => setConfirm(null)}>{tm("Cancel")}</Button>
              <Button
                kind="danger"
                busy={busy}
                disabled={onlyData && !restoreData}
                onClick={() => void act(() => rollbackUpdate(restoreData))}
              >
                {tm("Go back")}
              </Button>
            </>
          }
        >
          <p className="text-xs text-ink/80">
            {tm("The AI Box is unavailable for a few minutes while the previous version starts.")}
          </p>
          {onlyData && (
            <p className="text-xs text-ink/60">
              {tm("The previous version runs already; going back now only restores the data copy.")}
            </p>
          )}
          {state.last.data_copy && (
            <Checkbox
              checked={restoreData}
              onChange={setRestoreData}
              label={tm(
                "Also restore the data as it was before the update (everything saved since then is lost)",
              )}
            />
          )}
        </Dialog>
      )}
    </div>
  );
}
