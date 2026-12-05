/* F2 (R-M12): scheduling an approved office task, and the user's schedules in
   the task list.

   The box decides everything that matters: who may schedule (first round:
   ViVeSecBox users), the drives a run may read (computed again at each run),
   when it starts and what is saved. This module offers the rule, shows the
   box's answer and words its refusals. Times are the box's own (its zone is
   shown), never the browser's. */

import { useCallback, useEffect, useState } from "react";
import { CalendarClock, Loader2, Pause, Play, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { useLang } from "./i18n";
import { ACCENT, ON_ACCENT } from "./brand";
import { ruleText, scheduleOutcomeText, skipReasonText, weekdayNames } from "./schedule-text";
import {
  AdapterError,
  createOfficeSchedule,
  deleteOfficeSchedule,
  listOfficeSchedules,
  setOfficeScheduleState,
  type OfficeSchedule,
  type OfficeScheduleList,
  type OfficeScheduleRule,
  type OfficeTaskView,
} from "@/lib/api/rag.functions";

type Tm = (text: string) => string;

const BUTTON =
  "inline-flex items-center gap-1.5 rounded-lg border border-ink/15 px-2.5 py-1 text-xs transition hover:bg-ink/10 disabled:cursor-default disabled:opacity-50";
const FIELD =
  "rounded-md border border-ink/15 bg-transparent px-2 py-1 text-[12px] text-ink outline-none focus:border-ink/40";
const REFRESH_MS = 60_000;
const CHANGED = "vivesec:schedules-changed";

/* ---------- One shared list per drive: the panel asks whether it may offer
   scheduling, the task list shows the schedules. ---------- */
type Entry = { list: OfficeScheduleList | null; error: unknown; listeners: Set<() => void> };
const entries = new Map<string, Entry>();

function entryOf(drive: string): Entry {
  let entry = entries.get(drive);
  if (!entry) {
    entry = { list: null, error: null, listeners: new Set() };
    entries.set(drive, entry);
  }
  return entry;
}

async function refresh(drive: string) {
  const entry = entryOf(drive);
  try {
    entry.list = await listOfficeSchedules(drive || undefined);
    entry.error = null;
  } catch (err) {
    entry.error = err;
  }
  entry.listeners.forEach((listener) => listener());
}

/** Tell every list on the page that the schedules changed. */
function schedulesChanged() {
  window.dispatchEvent(new Event(CHANGED));
}

function useSchedules(drive: string, refreshKey?: unknown) {
  const [, setTick] = useState(0);
  const entry = entryOf(drive);
  useEffect(() => {
    const listener = () => setTick((n) => n + 1);
    const current = entryOf(drive);
    current.listeners.add(listener);
    const again = () => void refresh(drive);
    window.addEventListener(CHANGED, again);
    const timer = window.setInterval(again, REFRESH_MS);
    return () => {
      current.listeners.delete(listener);
      window.removeEventListener(CHANGED, again);
      window.clearInterval(timer);
    };
  }, [drive]);
  useEffect(() => {
    void refresh(drive);
  }, [drive, refreshKey]);
  return { list: entry.list, error: entry.error, reload: () => refresh(drive) };
}

/** A refusal of a schedule call in words. */
function scheduleErrorText(err: unknown, tm: Tm): string {
  const code = err instanceof AdapterError ? err.code : undefined;
  switch (code) {
    case "schedule_unsupported":
      return tm(
        "Scheduling is available only in the Office AI opened from the ViVeSecBox for now.",
      );
    case "schedule_off":
      return tm("Scheduling is not switched on on this box.");
    case "not_approved":
      return tm("Approve the result before scheduling the task.");
    case "invalid_recurrence":
      return tm("The schedule is not valid: check the days and the time.");
    case "out_of_scope":
      return tm("A drive of the task is outside the rooms you may use.");
    case "schedule_limit":
      return tm("You have reached the number of schedules allowed on this box.");
    case "output_unavailable":
      return tm("This output was not made for the task: the filled sample or the own report.");
    case "query log unavailable":
      return tm("The box cannot log the request right now, so it does not run it.");
    default:
      break;
  }
  if (err instanceof AdapterError && err.status === 404) {
    return tm("The schedule was not found: it may have been deleted.");
  }
  return err instanceof Error && err.message ? err.message : tm("The box refused the request.");
}

type Output = "template" | "docx" | "xlsx" | "pptx";

function minutesOf(time: string) {
  const [h, m] = time.split(":").map((part) => Number(part));
  return (h || 0) * 60 + (m || 0);
}

function clock(minutes: number) {
  const day = ((minutes % 1440) + 1440) % 1440;
  return `${String(Math.floor(day / 60)).padStart(2, "0")}:${String(day % 60).padStart(2, "0")}`;
}

/** The scheduling form of an approved task (the panel's "Schedule…" button). */
export function ScheduleButton({ view, drive }: { view: OfficeTaskView; drive: string }) {
  const { tm, lang } = useLang();
  const { list } = useSchedules(drive);
  const [open, setOpen] = useState(false);
  const [freq, setFreq] = useState<OfficeScheduleRule["freq"]>("daily");
  const [weekdaysOnly, setWeekdaysOnly] = useState(false);
  const [days, setDays] = useState<number[]>([0]);
  const [day, setDay] = useState<number | "last">(1);
  const [time, setTime] = useState("07:00");
  const filled = view.outputs.includes("template") && view.template?.status === "filled";
  const lastSave = [...view.saves].reverse().find((save) => save.format);
  const [output, setOutput] = useState<Output>(() =>
    lastSave?.output === "template" && filled
      ? "template"
      : lastSave?.format === "xlsx" || lastSave?.format === "pptx"
        ? lastSave.format
        : filled
          ? "template"
          : "docx",
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  if (!list) return null;
  if (!list.supported) {
    return list.reason === "web_account" ? (
      <div className="text-[11.5px] text-ink/50">
        {tm("Scheduling is available only in the Office AI opened from the ViVeSecBox for now.")}
      </div>
    ) : null;
  }

  // The box starts earlier by its estimate: 1.5 x this run, at least 15 minutes.
  const ran = view.started && view.finished ? Math.max(0, (view.finished - view.started) / 60) : 0;
  const lead = Math.ceil(Math.max(15, ran * 1.5) / 5) * 5;
  const start = clock(minutesOf(time) - lead);
  const daytime = minutesOf(time) >= 8 * 60 && minutesOf(time) < 18 * 60;
  const names = weekdayNames(lang);
  const rule: OfficeScheduleRule =
    freq === "weekly"
      ? { freq, time, days }
      : freq === "monthly"
        ? { freq, time, day }
        : { freq, time, weekdays_only: weekdaysOnly };
  const ready = freq !== "weekly" || days.length > 0;

  async function create() {
    setBusy(true);
    setError("");
    try {
      const made = await createOfficeSchedule({
        jobId: view.jobId,
        recurrence: rule,
        output: output === "template" ? "template" : "report",
        format: output === "template" ? undefined : output,
        drive: drive || undefined,
      });
      toast.success(tm("Task scheduled"), {
        description: made.nextDueLocal
          ? tm("The next result is ready by {time} (time of the box).").replace(
              "{time}",
              made.nextDueLocal,
            )
          : undefined,
      });
      setOpen(false);
      schedulesChanged();
    } catch (err) {
      setError(scheduleErrorText(err, tm));
    } finally {
      setBusy(false);
    }
  }

  if (!open) {
    return (
      <button type="button" onClick={() => setOpen(true)} className={BUTTON}>
        <CalendarClock className="h-3.5 w-3.5" />
        {tm("Schedule…")}
      </button>
    );
  }

  return (
    <div className="space-y-2.5 rounded-xl border border-ink/15 bg-ink/[0.03] p-3 text-[12px]">
      <div className="flex items-center gap-1.5 font-semibold text-ink">
        <CalendarClock className="h-3.5 w-3.5" />
        {tm("Schedule the task")}
      </div>
      <label className="flex flex-wrap items-center gap-2">
        <span className="text-ink/60">{tm("Repeat")}</span>
        <select
          value={freq}
          onChange={(e) => setFreq(e.target.value as OfficeScheduleRule["freq"])}
          className={FIELD}
        >
          <option value="daily">{tm("Daily")}</option>
          <option value="weekly">{tm("Weekly")}</option>
          <option value="monthly">{tm("Monthly")}</option>
        </select>
      </label>
      {freq === "daily" && (
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={weekdaysOnly}
            onChange={(e) => setWeekdaysOnly(e.target.checked)}
          />
          {tm("Only on weekdays (Monday to Friday)")}
        </label>
      )}
      {freq === "weekly" && (
        <div className="flex flex-wrap gap-1">
          {names.map((name, index) => {
            const on = days.includes(index);
            return (
              <button
                key={name}
                type="button"
                aria-pressed={on}
                onClick={() =>
                  setDays((prev) =>
                    on ? prev.filter((d) => d !== index) : [...prev, index].sort(),
                  )
                }
                className={`rounded-full border px-2 py-0.5 text-[11px] ${
                  on ? "border-ink/40 bg-ink/15 text-ink" : "border-ink/15 text-ink/60"
                }`}
              >
                {name}
              </button>
            );
          })}
        </div>
      )}
      {freq === "monthly" && (
        <label className="flex flex-wrap items-center gap-2">
          <span className="text-ink/60">{tm("Day of the month")}</span>
          <select
            value={String(day)}
            onChange={(e) => setDay(e.target.value === "last" ? "last" : Number(e.target.value))}
            className={FIELD}
          >
            {Array.from({ length: 31 }, (_, i) => (
              <option key={i + 1} value={String(i + 1)}>
                {i + 1}
              </option>
            ))}
            <option value="last">{tm("Last day of the month")}</option>
          </select>
        </label>
      )}
      <label className="flex flex-wrap items-center gap-2">
        <span className="text-ink/60">{tm("Ready by")}</span>
        <input
          type="time"
          step={300}
          value={time}
          onChange={(e) => setTime(e.target.value.slice(0, 5) || "07:00")}
          className={FIELD}
        />
        <span className="text-ink/50">
          {tm("time of the box ({zone})").replace("{zone}", list.timezone)}
        </span>
      </label>
      <div className="text-[11.5px] text-ink/60">
        {tm("The box starts the task earlier, at about {time}.").replace("{time}", start)}
      </div>
      {daytime && (
        <div className="text-[11.5px] text-amber-800 dark:text-amber-200">
          {tm(
            "During the working day the run waits in line with the other tasks: an early-morning time is better.",
          )}
        </div>
      )}
      {minutesOf(time) % 5 !== 0 && (
        <div className="text-[11.5px] text-rose-700 dark:text-rose-300">
          {tm("Choose a time in steps of 5 minutes.")}
        </div>
      )}
      <label className="flex flex-wrap items-center gap-2">
        <span className="text-ink/60">{tm("Save as")}</span>
        <select
          value={output}
          onChange={(e) => setOutput(e.target.value as Output)}
          className={FIELD}
        >
          {filled && (
            <option value="template">
              {tm("The filled sample ({format})").replace(
                "{format}",
                (view.template?.format ?? "").toUpperCase(),
              )}
            </option>
          )}
          <option value="docx">{tm("Report as DOCX")}</option>
          <option value="xlsx">{tm("Report as XLSX")}</option>
          <option value="pptx">{tm("Report as PPTX")}</option>
        </select>
      </label>
      <div className="rounded-lg border border-ink/10 bg-ink/[0.03] p-2 text-[11.5px] text-ink/70">
        <div className="mb-1 text-[10.5px] font-semibold uppercase tracking-wide text-ink/40">
          {tm("The request that runs")}
        </div>
        <div className="whitespace-pre-wrap">
          {view.rootQuery && view.refines ? view.rootQuery : view.query}
        </div>
        <div className="mt-1 text-ink/50">
          {tm(
            "A week, month or quarter named in the request moves with each run and keeps its distance from the run's day; words like 'last week' are read from the run's day.",
          )}
        </div>
      </div>
      <div className="text-[11.5px] text-ink/70">
        {tm(
          "Only a complete result is saved automatically, marked 'Scheduled run, without human approval'. A partial result waits for your approval; a question or an error only shows in the task list.",
        )}
      </div>
      <div className="text-[11.5px] text-ink/50">
        {tm(
          "Each run reads the folders as they are then and checks your access again; without access to a drive the schedule pauses.",
        )}
      </div>
      {error && (
        <div className="rounded-lg border border-rose-400/40 bg-rose-500/10 px-3 py-2 text-rose-800 dark:text-rose-100">
          {error}
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => void create()}
          disabled={busy || !ready || minutesOf(time) % 5 !== 0}
          className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition disabled:cursor-default disabled:opacity-50"
          style={{ backgroundColor: ACCENT, color: ON_ACCENT }}
        >
          {busy ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <CalendarClock className="h-3.5 w-3.5" />
          )}
          {tm("Schedule")}
        </button>
        <button type="button" onClick={() => setOpen(false)} className={BUTTON}>
          {tm("Cancel")}
        </button>
      </div>
    </div>
  );
}

function ScheduleRow({
  schedule,
  drive,
  onOpenTask,
}: {
  schedule: OfficeSchedule;
  drive: string;
  onOpenTask?: (jobId: string) => void;
}) {
  const { tm, lang } = useLang();
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const paused = schedule.state === "paused";

  async function act(work: () => Promise<unknown>) {
    setBusy(true);
    try {
      await work();
      schedulesChanged();
    } catch (err) {
      toast.error(scheduleErrorText(err, tm));
    } finally {
      setBusy(false);
      setConfirming(false);
    }
  }

  const last = schedule.last;
  const lastText =
    last?.outcome === "saved" ? tm("Last run: saved") : last ? scheduleOutcomeText(last, tm) : null;
  return (
    <div className="flex items-start gap-2 py-2">
      <CalendarClock
        className={`mt-0.5 h-3.5 w-3.5 shrink-0 ${paused ? "text-ink/30" : "text-brand-soft"}`}
      />
      <div className="min-w-0 flex-1 space-y-0.5">
        <button
          type="button"
          disabled={!schedule.jobId || !onOpenTask}
          onClick={() => schedule.jobId && onOpenTask?.(schedule.jobId)}
          className="block max-w-full truncate text-left text-[12px] text-ink/85 hover:underline disabled:no-underline"
          title={schedule.query}
        >
          {schedule.title}
        </button>
        <div className="text-[10.5px] text-ink/50">{ruleText(schedule.recurrence, lang, tm)}</div>
        {paused ? (
          <div className="text-[10.5px] text-amber-800 dark:text-amber-200">
            {tm("Paused: {reason}").replace("{reason}", skipReasonText(schedule.pausedReason, tm))}
          </div>
        ) : (
          schedule.nextDueLocal && (
            <div className="text-[10.5px] text-ink/45">
              {tm("Next result ready by {time}, starts at about {start}")
                .replace("{time}", schedule.nextDueLocal)
                .replace("{start}", (schedule.nextStartLocal ?? "").slice(11))}
            </div>
          )
        )}
        {lastText && <div className="text-[10.5px] text-ink/45">{lastText}</div>}
      </div>
      {confirming ? (
        <span className="flex shrink-0 items-center gap-1">
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              void act(() => deleteOfficeSchedule(schedule.scheduleId, drive || undefined))
            }
            className="rounded-md border border-rose-400/40 bg-rose-500/15 px-2 py-1 text-[10.5px] font-semibold text-rose-800 dark:text-rose-100"
          >
            {tm("Delete")}
          </button>
          <button
            type="button"
            onClick={() => setConfirming(false)}
            className="rounded-md px-1.5 py-1 text-[10.5px] text-ink/50 hover:bg-ink/10"
          >
            {tm("Cancel")}
          </button>
        </span>
      ) : (
        <span className="flex shrink-0 items-center gap-0.5">
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              void act(() =>
                setOfficeScheduleState(
                  schedule.scheduleId,
                  paused ? "active" : "paused",
                  drive || undefined,
                ),
              )
            }
            className="grid h-7 w-7 place-items-center rounded-md text-ink/45 hover:bg-ink/10 hover:text-ink disabled:opacity-40"
            title={paused ? tm("Resume the schedule") : tm("Pause the schedule")}
            aria-label={paused ? tm("Resume the schedule") : tm("Pause the schedule")}
          >
            {busy ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : paused ? (
              <Play className="h-3.5 w-3.5" />
            ) : (
              <Pause className="h-3.5 w-3.5" />
            )}
          </button>
          <button
            type="button"
            onClick={() => setConfirming(true)}
            className="grid h-7 w-7 place-items-center rounded-md text-ink/35 hover:bg-ink/10 hover:text-rose-800 dark:hover:text-rose-200"
            title={tm("Delete the schedule")}
            aria-label={tm("Delete the schedule")}
          >
            <Trash2 className="h-3.5 w-3.5" />
          </button>
        </span>
      )}
    </div>
  );
}

/** The "Schedules" section of the task list; nothing when the user has none. */
export function ScheduleList({
  drive,
  refreshKey,
  onOpenTask,
}: {
  drive: string;
  refreshKey?: unknown;
  onOpenTask?: (jobId: string) => void;
}) {
  const { tm } = useLang();
  const { list } = useSchedules(drive, refreshKey);
  const openTask = useCallback((jobId: string) => onOpenTask?.(jobId), [onOpenTask]);
  if (!list || list.schedules.length === 0) return null;
  return (
    <div className="border-b border-ink/10 pb-3">
      <div className="mb-1 flex items-center gap-2 text-[11px] font-semibold uppercase text-ink/45">
        <CalendarClock className="h-3.5 w-3.5" />
        {tm("Schedules")}
        <span className="ml-auto font-normal normal-case text-ink/30">{list.schedules.length}</span>
      </div>
      <div className="mb-1 text-[10.5px] text-ink/40">
        {tm("Times are the box's time ({zone}).").replace("{zone}", list.timezone)}
      </div>
      <div className="divide-y divide-ink/5 border-y border-ink/5">
        {list.schedules.map((schedule) => (
          <ScheduleRow
            key={schedule.scheduleId}
            schedule={schedule}
            drive={drive}
            onOpenTask={openTask}
          />
        ))}
      </div>
    </div>
  );
}
