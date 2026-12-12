// The machine's status and its shutdown (E70). One DGX Spark runs every
// instance (the Matrix AI and the Office AI): the administrator of any of them
// may shut it down or restart it, and every instance's page shows the same
// shutdown. The adapter only writes the request; the host (matrix_updater/
// power.py) waits for the running tasks of every instance, then stops the
// machine. The box has no LED, so once the connection is gone the page tells
// how long the machine needs to go off: it is off when the fan stops, and the
// page notices when it is switched on again. A short press of the power button
// waits for the tasks the same way, and a shutdown from the machine itself
// (a shell) shows up too: the page polls every few seconds to catch them.

import { useCallback, useEffect, useRef, useState } from "react";
import { Activity, Power, RotateCcw, Server } from "lucide-react";

import {
  AdminError,
  readPower,
  requestPower,
  type PowerAction,
  type PowerHost,
  type PowerMode,
  type PowerState,
  type PowerView,
} from "@/lib/auth/admin-client";
import { useLang, type Lang } from "../i18n";
import { Badge, Button, Card, Dialog, Notice, errorText, fill, formatTime, type Tm } from "./ui";

// Fast while a shutdown is under way. Idle polling stays short as well: a press
// of the power button or a shutdown from a shell must be seen before the
// adapter stops (its services stop within about a minute).
const POLL_ACTIVE_MS = 2_000;
const POLL_IDLE_MS = 5_000;
const POLL_GONE_MS = 5_000;
// Without an earlier measurement, the services stop in about this long.
const DEFAULT_STOP_SECONDS = 60;
// The firmware's own power-off after the services stopped.
const POWER_OFF_MARGIN_SECONDS = 30;

const INSTANCE_NAME: Record<string, string> = { main: "Matrix AI", office: "Office AI" };

const REASON_TEXT: Record<string, string> = {
  update_running: "An update was running.",
  power_off: "Shutting down from the administration page is switched off on this AI Box.",
  stale_request: "The request was older than the last restart of the AI Box.",
  cancelled: "An administrator cancelled it.",
  failed: "The machine did not accept the command.",
  other: "The AI Box gave an unknown reason.",
};

const DISK_NAME: Record<string, string> = {
  system: "System disk",
  data: "Data",
  models: "Language models",
};

// Codes whose shared text speaks of the updater.
const POWER_ERROR_TEXT: Record<string, string> = {
  request_pending: "A request is already waiting for the AI Box.",
};

type Gone = { since: number; action: PowerAction; bootId: string | null };

const gb = (bytes: number | null | undefined) =>
  bytes == null ? "—" : `${(bytes / 1e9).toFixed(bytes >= 100e9 ? 0 : 1)} GB`;

function duration(seconds: number | null | undefined, tm: Tm): string {
  if (seconds == null) return "—";
  const d = Math.floor(seconds / 86400);
  const h = Math.floor((seconds % 86400) / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  if (d > 0) return fill(tm("{d} d {h} h"), { d, h });
  if (h > 0) return fill(tm("{h} h {m} min"), { h, m });
  if (m > 0) return fill(tm("{m} min"), { m });
  return fill(tm("{s} s"), { s: Math.max(0, Math.floor(seconds)) });
}

function clock(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

function powerErrorText(err: unknown, tm: Tm): string {
  if (err instanceof AdminError && POWER_ERROR_TEXT[err.code])
    return tm(POWER_ERROR_TEXT[err.code]);
  return errorText(err, tm);
}

const lostConnection = (err: unknown) =>
  err instanceof AdminError && (err.code === "network" || err.status >= 500);

export function PowerTab() {
  const { tm, lang } = useLang();
  const [view, setView] = useState<PowerView | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState<PowerAction | null>(null);
  const [mode, setMode] = useState<PowerMode>("wait");
  const [gone, setGone] = useState<Gone | null>(null);
  const [back, setBack] = useState<PowerAction | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const last = useRef<PowerView | null>(null);
  const goneRef = useRef<Gone | null>(null);

  const load = useCallback(async () => {
    try {
      const res = await readPower();
      const lost = goneRef.current;
      if (lost) {
        // A restart (or a switch-on after a shutdown) is over once the host reports a new boot. The same
        // boot answering again, without stopping, was a short break of the connection.
        const host = res.host ?? null;
        const newBoot =
          res.host_current === true && !!host?.boot_id && host.boot_id !== lost.bootId;
        if (newBoot || (res.host_current === true && res.power?.phase !== "stopping")) {
          setBack(newBoot ? lost.action : null);
          goneRef.current = null;
          setGone(null);
        }
      }
      setView(res);
      last.current = res;
      setError("");
    } catch (err) {
      const before = last.current;
      const phase = before?.power?.phase;
      // A waiting request names the new action; the state may still hold an older one.
      const asked = before?.pending?.action;
      const action = asked === "poweroff" || asked === "reboot" ? asked : before?.power?.action;
      const expected =
        phase === "stopping" ||
        ((phase === "draining" || before?.pending) &&
          (action === "poweroff" || action === "reboot"));
      if (lostConnection(err) && (goneRef.current || expected)) {
        if (!goneRef.current) {
          const lost: Gone = {
            since: Date.now(),
            action: action === "reboot" ? "reboot" : "poweroff",
            bootId: before?.host?.boot_id ?? null,
          };
          goneRef.current = lost;
          setGone(lost);
        }
        setError("");
      } else {
        setError(powerErrorText(err, tm));
      }
    }
  }, [tm]);

  useEffect(() => {
    void load();
  }, [load]);

  const power = view?.power ?? null;
  const active = !!view?.pending || power?.phase === "draining" || power?.phase === "stopping";
  const interval = gone ? POLL_GONE_MS : active ? POLL_ACTIVE_MS : POLL_IDLE_MS;
  useEffect(() => {
    const timer = window.setInterval(() => void load(), interval);
    return () => window.clearInterval(timer);
  }, [interval, load]);

  useEffect(() => {
    if (!gone && power?.phase !== "draining") return;
    const timer = window.setInterval(() => setNow(Date.now()), 1_000);
    return () => window.clearInterval(timer);
  }, [gone, power?.phase]);

  const send = async (action: PowerAction | "cancel" | "now", how?: PowerMode) => {
    setBusy(true);
    setError("");
    setBack(null);
    try {
      const res = await requestPower(action, how);
      setView(res);
      last.current = res;
      setConfirm(null);
    } catch (err) {
      setError(powerErrorText(err, tm));
    } finally {
      setBusy(false);
    }
  };

  const host = view?.host ?? null;
  const current = view?.host_current === true;
  const drainMinutes = host?.drain_minutes ?? 60;
  const blocked = !current || !host?.enabled || view?.update_busy || host?.update_busy;
  const canRequest = !!view?.enabled && !blocked && !active && !gone;

  return (
    <div className="space-y-4">
      <Card
        title={tm("Shut down and restart")}
        icon={<Power className="h-4 w-4" />}
        actions={
          view?.enabled && (
            <>
              <Button
                disabled={!canRequest}
                onClick={() => {
                  setMode("wait");
                  setConfirm("reboot");
                }}
              >
                <RotateCcw className="h-3.5 w-3.5" />
                {tm("Restart")}
              </Button>
              <Button
                kind="danger"
                disabled={!canRequest}
                onClick={() => {
                  setMode("wait");
                  setConfirm("poweroff");
                }}
              >
                <Power className="h-3.5 w-3.5" />
                {tm("Shut down")}
              </Button>
            </>
          )
        }
      >
        <div className="space-y-3 text-xs">
          {error && <Notice tone="error">{error}</Notice>}
          {view && !view.enabled && (
            <p className="text-ink/60">
              {tm("This AI Box cannot be shut down from the administration page.")}
            </p>
          )}
          {gone ? (
            <GoneNotice gone={gone} power={power} now={now} tm={tm} />
          ) : (
            view?.enabled && (
              <Progress
                view={view}
                now={now}
                busy={busy}
                back={back}
                lang={lang}
                tm={tm}
                onSend={(action) => void send(action)}
              />
            )
          )}
          {view?.enabled && !gone && !active && blocked && (
            <Notice tone="warn">
              {!current
                ? tm(
                    "The status service of the AI Box does not answer, so it cannot be shut down from here.",
                  )
                : !host?.enabled
                  ? tm("Shutting down from the administration page is switched off on this AI Box.")
                  : tm("An update is running. Wait until it has finished.")}
            </Notice>
          )}
          {view?.enabled && !gone && (
            <p className="text-ink/50">
              {host?.button
                ? tm(
                    "Use these buttons or a short press of the power button: the AI Box first finishes its running tasks (a second press of the power button shuts it down at once). Never unplug the power cable while it runs. It stops the Matrix AI, the Office AI and the connection to the ViVeSecBox together.",
                  )
                : tm(
                    "Use these buttons instead of the power button or the power cable: the AI Box first finishes or stops its tasks. It stops the Matrix AI, the Office AI and the connection to the ViVeSecBox together.",
                  )}
            </p>
          )}
        </div>
      </Card>

      {view?.enabled && host && !gone && (
        <HostCard host={host} current={current} jobs={view.jobs} lang={lang} tm={tm} />
      )}

      {confirm && (
        <Dialog
          title={confirm === "poweroff" ? tm("Shut down the AI Box?") : tm("Restart the AI Box?")}
          onClose={() => setConfirm(null)}
          footer={
            <>
              <Button onClick={() => setConfirm(null)}>{tm("Cancel")}</Button>
              <Button kind="danger" busy={busy} onClick={() => void send(confirm, mode)}>
                {confirm === "poweroff" ? tm("Shut down") : tm("Restart")}
              </Button>
            </>
          }
        >
          <Notice tone="warn">
            {tm(
              "This stops the whole machine: the Matrix AI, the Office AI and the connection to the ViVeSecBox. Signed-in users are not warned.",
            )}
          </Notice>
          <fieldset className="space-y-2 text-xs text-ink/80">
            <label className="flex cursor-pointer items-start gap-2">
              <input
                type="radio"
                name="power-mode"
                checked={mode === "wait"}
                onChange={() => setMode("wait")}
                className="mt-0.5 h-3.5 w-3.5 accent-[#8C49E9]"
              />
              <span>
                {fill(
                  tm(
                    "Let the running tasks finish first (at most {n} minutes); no new task starts meanwhile",
                  ),
                  { n: drainMinutes },
                )}
              </span>
            </label>
            <label className="flex cursor-pointer items-start gap-2">
              <input
                type="radio"
                name="power-mode"
                checked={mode === "now"}
                onChange={() => setMode("now")}
                className="mt-0.5 h-3.5 w-3.5 accent-[#8C49E9]"
              />
              <span>{tm("Now: running tasks are interrupted")}</span>
            </label>
          </fieldset>
          <p className="text-xs text-ink/60">
            {confirm === "poweroff"
              ? tm(
                  "The AI Box has no light: it is off when its fan stops. To switch it on again, press its power button.",
                )
              : tm("The AI Box is unavailable for a few minutes while it restarts.")}
          </p>
        </Dialog>
      )}
    </div>
  );
}

function Progress({
  view,
  now,
  busy,
  back,
  lang,
  tm,
  onSend,
}: {
  view: PowerView;
  now: number;
  busy: boolean;
  back: PowerAction | null;
  lang: Lang;
  tm: Tm;
  onSend: (action: "cancel" | "now") => void;
}) {
  const power = view.power;
  const pending = view.pending ?? null;
  if (!power) return null;
  const off = power.action === "poweroff";
  const who =
    power.source === "button"
      ? tm("Started with the power button of the AI Box.")
      : power.source === "system"
        ? tm("Started on the machine itself (for example from the command line).")
        : power.by
          ? fill(tm("Requested by {user}."), { user: power.by })
          : "";
  return (
    <>
      {back && (
        <Notice tone="ok">
          {back === "reboot"
            ? tm("The AI Box has restarted and runs again.")
            : tm("The AI Box was switched on again and runs.")}
        </Notice>
      )}
      {pending && (
        <Notice tone={pending.stuck ? "error" : "warn"}>
          {pending.stuck
            ? tm(
                "The AI Box has not picked up the request. Check that its power service runs (vivesec-matrix-power-request.path).",
              )
            : tm("Handing the request to the AI Box…")}
        </Notice>
      )}
      {power.phase === "draining" && (
        <div className="space-y-2 rounded-xl border border-amber-400/40 bg-amber-500/10 p-3">
          <div className="font-semibold text-amber-800 dark:text-amber-100">
            {off
              ? tm("Shutting down: waiting for the running tasks")
              : tm("Restarting: waiting for the running tasks")}
          </div>
          <p className="text-ink/75">
            {power.deadline && !power.update_busy
              ? fill(tm("No new task starts. At {time} it goes ahead anyway ({left} left)."), {
                  time: formatTime(power.deadline, lang),
                  left: clock(power.deadline - now / 1000),
                })
              : tm("No new task starts.")}{" "}
            {who}
          </p>
          {power.update_busy && (
            <p className="text-amber-800 dark:text-amber-100">
              {tm("An update is running: the AI Box waits until it has finished, then shuts down.")}
            </p>
          )}
          {power.instances.length > 0 && (
            <table className="text-left">
              <thead className="text-ink/50">
                <tr>
                  <th className="pr-4 font-normal">{tm("Application")}</th>
                  <th className="pr-4 font-normal">{tm("Running")}</th>
                  <th className="font-normal">{tm("Waiting")}</th>
                </tr>
              </thead>
              <tbody>
                {power.instances.map((item) => (
                  <tr key={item.name}>
                    <td className="pr-4">{INSTANCE_NAME[item.name] ?? item.name}</td>
                    <td className="pr-4">{item.reported ? (item.running ?? "—") : "—"}</td>
                    <td>
                      {item.reported ? (item.queued ?? "—") : tm("does not answer (taken as idle)")}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <div className="flex flex-wrap gap-2">
            <Button busy={busy} disabled={!!pending} onClick={() => onSend("cancel")}>
              {off ? tm("Cancel the shutdown") : tm("Cancel the restart")}
            </Button>
            <Button kind="danger" busy={busy} disabled={!!pending} onClick={() => onSend("now")}>
              {off ? tm("Shut down now") : tm("Restart now")}
            </Button>
          </div>
        </div>
      )}
      {power.phase === "stopping" && (
        <Notice tone="warn">
          {off
            ? tm("The AI Box is shutting down: its services are stopping.")
            : tm("The AI Box is restarting: its services are stopping.")}{" "}
          {who}
        </Notice>
      )}
      {power.phase === "refused" && (
        <Notice tone="warn">
          {fill(tm("The request of {time} was refused."), {
            time: formatTime(power.at, lang),
          })}{" "}
          {tm(REASON_TEXT[power.reason ?? "other"] ?? REASON_TEXT.other)}
        </Notice>
      )}
      {power.phase === "cancelled" && (
        <Notice tone="ok">
          {fill(
            tm(
              power.action === "reboot"
                ? power.reason === "cancelled"
                  ? "The restart was cancelled at {time}; the AI Box runs on."
                  : "The restart was stopped at {time}; the AI Box runs on."
                : power.reason === "cancelled"
                  ? "The shutdown was cancelled at {time}; the AI Box runs on."
                  : "The shutdown was stopped at {time}; the AI Box runs on.",
            ),
            { time: formatTime(power.at, lang) },
          )}
        </Notice>
      )}
      {power.phase === "failed" && (
        <Notice tone="error">
          {fill(tm("The shutdown failed at {time}; the AI Box runs on."), {
            time: formatTime(power.at, lang),
          })}
          {power.error && <span className="mt-1 block break-all font-mono">{power.error}</span>}
        </Notice>
      )}
      {power.phase === "idle" && !pending && power.last && (
        <p className="text-ink/60">
          {fill(tm(lastText(power.last.action, power.last.source)), {
            time: formatTime(power.last.issued_at, lang),
            user: power.last.by ?? "—",
            took: duration(power.last.services_stopped_seconds, tm),
          })}
        </p>
      )}
    </>
  );
}

function lastText(action: PowerAction, source: PowerState["source"]): string {
  if (source === "button")
    return "Last shut down at {time} with the power button; its services stopped in {took}.";
  if (source === "system")
    return action === "poweroff"
      ? "Last shut down at {time} on the machine itself; its services stopped in {took}."
      : "Last restarted at {time} on the machine itself; its services stopped in {took}.";
  return action === "poweroff"
    ? "Last shut down at {time} by {user}; its services stopped in {took}."
    : "Last restarted at {time} by {user}; its services stopped in {took}.";
}

function GoneNotice({
  gone,
  power,
  now,
  tm,
}: {
  gone: Gone;
  power: PowerState | null;
  now: number;
  tm: Tm;
}) {
  const elapsed = (now - gone.since) / 1000;
  if (gone.action === "reboot") {
    return (
      <Notice tone="warn">
        {fill(
          tm(
            "The AI Box is restarting ({elapsed}). This page reconnects by itself when it runs again.",
          ),
          { elapsed: clock(elapsed) },
        )}
      </Notice>
    );
  }
  const expected =
    (power?.last?.services_stopped_seconds ?? DEFAULT_STOP_SECONDS) + POWER_OFF_MARGIN_SECONDS;
  const left = expected - elapsed;
  return (
    <div className="space-y-2">
      <Notice tone={left > 0 ? "warn" : "ok"}>
        {left > 0
          ? fill(tm("The AI Box is shutting down ({elapsed}). It should be off in about {left}."), {
              elapsed: clock(elapsed),
              left: clock(left),
            })
          : fill(tm("The AI Box should be off by now ({elapsed})."), { elapsed: clock(elapsed) })}
      </Notice>
      <p className="text-ink/60">
        {tm(
          "The AI Box has no light: it is off when its fan stops. Only then unplug it. To switch it on again, press its power button.",
        )}{" "}
        {tm("This page notices by itself when the AI Box is switched on again.")}
      </p>
    </div>
  );
}

function HostCard({
  host,
  current,
  jobs,
  lang,
  tm,
}: {
  host: PowerHost;
  current: boolean;
  jobs?: { running: number; queued: number };
  lang: Lang;
  tm: Tm;
}) {
  const usedMemory =
    host.memory.total != null && host.memory.available != null
      ? host.memory.total - host.memory.available
      : null;
  const tone = (ok: boolean, warn = false) => (ok ? "ok" : warn ? "warn" : "bad");
  return (
    <Card title={tm("Machine status")} icon={<Server className="h-4 w-4" />}>
      <div className="space-y-3 text-xs">
        {!current && (
          <Notice tone="warn">
            {fill(tm("These values are old: the AI Box last reported at {time}."), {
              time: formatTime(host.at, lang),
            })}
          </Notice>
        )}
        <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1">
          <dt className="text-ink/50">{tm("Running since")}</dt>
          <dd className="text-ink/85">
            {formatTime(host.booted_at, lang)} ({duration(host.uptime_seconds, tm)})
          </dd>
          <dt className="text-ink/50">{tm("Load (1, 5, 15 minutes)")}</dt>
          <dd className="text-ink/85">
            {host.load ? host.load.map((v) => v.toFixed(2)).join(" / ") : "—"}
            {host.cpus ? ` · ${fill(tm("{n} processor cores"), { n: host.cpus })}` : ""}
          </dd>
          <dt className="text-ink/50">{tm("Processor temperature")}</dt>
          <dd className="text-ink/85">
            {host.cpu_temp_c != null ? `${Math.round(host.cpu_temp_c)} °C` : "—"}
          </dd>
          <dt className="text-ink/50">{tm("Memory in use")}</dt>
          <dd className="text-ink/85">
            {fill(tm("{used} of {total}"), { used: gb(usedMemory), total: gb(host.memory.total) })}
          </dd>
          {host.gpu && (
            <>
              <dt className="text-ink/50">{tm("Graphics processor")}</dt>
              <dd className="text-ink/85">
                {[
                  host.gpu.name,
                  host.gpu.util != null ? `${Math.round(host.gpu.util)}%` : null,
                  host.gpu.temp_c != null ? `${Math.round(host.gpu.temp_c)} °C` : null,
                  host.gpu.power_w != null ? `${Math.round(host.gpu.power_w)} W` : null,
                ]
                  .filter(Boolean)
                  .join(" · ") || "—"}
              </dd>
            </>
          )}
          {host.disks.map((disk) => (
            <DiskRow key={disk.name} disk={disk} tm={tm} />
          ))}
          <dt className="text-ink/50">{tm("Encrypted storage")}</dt>
          <dd>
            {!host.vault.configured ? (
              <span className="text-ink/60">{tm("not set up")}</span>
            ) : host.vault.open ? (
              <Badge tone="ok">{tm("open")}</Badge>
            ) : (
              <Badge tone="bad">{tm("locked")}</Badge>
            )}
          </dd>
          {jobs && (
            <>
              <dt className="text-ink/50">{tm("Tasks of this application")}</dt>
              <dd className="text-ink/85">
                {fill(tm("{running} running, {queued} waiting"), jobs)}
              </dd>
            </>
          )}
          <dt className="text-ink/50">{tm("Power button")}</dt>
          <dd className="text-ink/85">
            {host.button ? tm("waits for the tasks") : tm("shuts down at once")}
          </dd>
          <dt className="text-ink/50">{tm("Reported at")}</dt>
          <dd className="text-ink/60">{formatTime(host.at, lang)}</dd>
        </dl>

        {(host.containers.length > 0 || host.units.length > 0) && (
          <div>
            <div className="mb-1.5 flex items-center gap-1.5 text-[11px] text-ink/50">
              <Activity className="h-3.5 w-3.5" />
              {tm("Services")}
            </div>
            <div className="flex flex-wrap gap-1.5">
              {host.containers.map((c) => (
                <Badge
                  key={c.name}
                  tone={tone(
                    c.state === "running" && c.health !== "unhealthy",
                    c.state === "restarting" || c.health === "starting",
                  )}
                >
                  {c.name}: {c.health ? `${c.state}, ${c.health}` : c.state}
                </Badge>
              ))}
              {host.units.map((u) => (
                <Badge
                  key={u.name}
                  tone={tone(
                    u.active === "active",
                    u.active === "inactive" || u.active === "activating",
                  )}
                >
                  {u.name}: {u.sub ?? u.active}
                </Badge>
              ))}
            </div>
          </div>
        )}
      </div>
    </Card>
  );
}

function DiskRow({ disk, tm }: { disk: PowerHost["disks"][number]; tm: Tm }) {
  const low = disk.total && disk.free != null ? disk.free / disk.total < 0.1 : false;
  return (
    <>
      <dt className="text-ink/50">{tm(DISK_NAME[disk.name] ?? disk.name)}</dt>
      <dd className={low ? "text-rose-700 dark:text-rose-300" : "text-ink/85"}>
        {fill(tm("{free} free of {total}"), { free: gb(disk.free), total: gb(disk.total) })}
      </dd>
    </>
  );
}
