/* F2 (R-M12): scheduling an office task, and the user's schedules in the task
   list.

   The box decides everything that matters: who may schedule (ViVeSecBox
   users), the drives a run may read and the drive it may save to (computed
   again at each run), when it starts and what is saved. This module offers the
   rule, shows the box's answer (the next run's request with its periods moved)
   and words its refusals. Times are the box's own (its zone is shown), never
   the browser's. */

import { useCallback, useEffect, useState, type ReactNode } from "react";
import { CalendarClock, Loader2, Pause, Pencil, Play, Trash2, Zap } from "lucide-react";
import { toast } from "sonner";
import { useLang } from "./i18n";
import { ACCENT, ON_ACCENT } from "./brand";
import { ruleText, scheduleOutcomeText, skipReasonText, weekdayNames } from "./schedule-text";
import { ScheduleExtrasFields } from "./ScheduleExtras";
import { DEFAULT_EXTRAS, extrasOf } from "./schedule-extras";
import {
  AdapterError,
  changeOfficeSchedule,
  createOfficeSchedule,
  deleteOfficeSchedule,
  listOfficeSchedules,
  listScope,
  previewOfficeSchedule,
  runOfficeScheduleNow,
  setOfficeScheduleState,
  type OfficeSchedule,
  type OfficeScheduleChoice,
  type OfficeScheduleList,
  type OfficeSchedulePreview,
  type OfficeScheduleRule,
  type OfficeTaskView,
  type ScheduleExtras,
  type ScopeDrive,
} from "@/lib/api/rag.functions";

type Tm = (text: string) => string;

const BUTTON =
  "inline-flex items-center gap-1.5 rounded-lg border border-ink/15 px-2.5 py-1 text-xs transition hover:bg-ink/10 disabled:cursor-default disabled:opacity-50";
const FIELD =
  "rounded-md border border-ink/15 bg-transparent px-2 py-1 text-[12px] text-ink outline-none focus:border-ink/40";
const ICON_BUTTON =
  "grid h-7 w-7 place-items-center rounded-md text-ink/45 hover:bg-ink/10 hover:text-ink disabled:opacity-40";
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
export function schedulesChanged() {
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
export function scheduleErrorText(err: unknown, tm: Tm): string {
  const code = err instanceof AdapterError ? err.code : typeof err === "string" ? err : undefined;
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
    case "running":
      return tm("The previous run of this schedule is still going.");
    case "awaiting_approval":
      return tm("The schedule switches on when you approve the first result.");
    case "user_locked":
      return tm("The schedule paused: your access is locked.");
    case "queue_full":
      return tm("Too many tasks are waiting: try again later.");
    case "box_shutting_down":
      return tm("The AI Box is shutting down and takes no new tasks. Try again after it is back.");
    case "source_unavailable":
      return tm("The files cannot be reached right now: try again later.");
    case "lifecycle_unavailable":
      return tm("Your access cannot be checked right now: try again later.");
    case "not_schedulable":
      return tm("Only a finished task of the task list can be scheduled.");
    case "paused_by_admin":
      return tm("An administrator paused this schedule: only an administrator can resume it.");
    case "folder_unsupported":
      return tm("A target folder can be set only in the box's own rooms.");
    case "folder_invalid":
    case "folder_too_long":
    case "folder_too_deep":
      return tm("The target folder is not valid: use folder names separated by '/', without '..'.");
    case "template_token":
    case "template_braces":
    case "template_character":
    case "template_too_long":
    case "template_invalid":
      return tm("The file name template is not valid: check the tokens and the characters.");
    case "case_numbers_off":
      return tm("Case numbers are not asked in this app.");
    case "case_numbering_off":
      return tm("This app issues no case numbers: a new number for each run cannot be set.");
    case "target_unsupported":
      return tm("The result can be saved only into a room of the box.");
    default:
      break;
  }
  if (code?.startsWith("unsupported format")) {
    return tm("This format cannot be made for the task: choose another one.");
  }
  if (err instanceof AdapterError && err.status === 404) {
    return tm("The schedule was not found: it may have been deleted.");
  }
  return err instanceof Error && err.message ? err.message : tm("The box refused the request.");
}

type Output = "template" | "docx" | "xlsx" | "pptx";

/** The form's state; `ruleOf` makes the box's rule of it. */
type Draft = {
  freq: OfficeScheduleRule["freq"];
  weekdaysOnly: boolean;
  days: number[];
  day: number | "last";
  time: string;
  output: Output;
  target: string;
};

function draftOf(rule: OfficeScheduleRule | null, output: Output, target: string): Draft {
  return {
    freq: rule?.freq ?? "daily",
    weekdaysOnly: !!rule?.weekdays_only,
    days: rule?.days?.length ? [...rule.days] : [0],
    day: rule?.day ?? 1,
    time: rule?.time || "07:00",
    output,
    target,
  };
}

function ruleOf(draft: Draft): OfficeScheduleRule {
  const { freq, time } = draft;
  return freq === "weekly"
    ? { freq, time, days: draft.days }
    : freq === "monthly"
      ? { freq, time, day: draft.day }
      : { freq, time, weekdays_only: draft.weekdaysOnly };
}

function outputOf(draft: Draft): Pick<OfficeScheduleChoice, "output" | "format"> {
  return draft.output === "template"
    ? { output: "template" }
    : { output: "report", format: draft.output };
}

function minutesOf(time: string) {
  const [h, m] = time.split(":").map((part) => Number(part));
  return (h || 0) * 60 + (m || 0);
}

function clock(minutes: number) {
  const day = ((minutes % 1440) + 1440) % 1440;
  return `${String(Math.floor(day / 60)).padStart(2, "0")}:${String(day % 60).padStart(2, "0")}`;
}

function valid(draft: Draft) {
  return (draft.freq !== "weekly" || draft.days.length > 0) && minutesOf(draft.time) % 5 === 0;
}

function driveName(path: string, drives: ScopeDrive[]) {
  const clean = path.replace(/\/+$/, "");
  return drives.find((d) => d.path.replace(/\/+$/, "") === clean)?.name || clean.split("/").pop();
}

/** The drives the caller is granted now: where a schedule may save (the box checks). */
function useTargets(drive: string, enabled = true) {
  const [drives, setDrives] = useState<ScopeDrive[]>([]);
  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    void listScope(drive || undefined).then((scope) => {
      if (!cancelled) setDrives(scope.drives);
    });
    return () => {
      cancelled = true;
    };
  }, [drive, enabled]);
  return drives;
}

/** The box's preview of the next run by the rule being edited. */
function usePreview(
  source: { jobId?: string; scheduleId?: string; proposalId?: string },
  rule: OfficeScheduleRule,
  ok: boolean,
  drive: string,
) {
  const [preview, setPreview] = useState<OfficeSchedulePreview | null>(null);
  const key = JSON.stringify([source, rule, ok, drive]);
  useEffect(() => {
    if (!ok) return;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      previewOfficeSchedule({ ...source, recurrence: rule, drive: drive || undefined })
        .then((p) => !cancelled && setPreview(p))
        .catch(() => !cancelled && setPreview(null));
    }, 300);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
    // `key` stands for the source, the rule and the drive
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return preview;
}

/** The fields of a schedule: rule, ready-by time, output, target, and the next
 *  run's request as the box will ask it. */
function ScheduleFields({
  draft,
  onChange,
  timezone,
  filledFormat,
  targets,
  preview,
  fallbackLead,
  fallbackQuery,
  disabled,
}: {
  draft: Draft;
  onChange: (draft: Draft) => void;
  timezone: string;
  /** The filled sample's format when the task gives one ("template" offered). */
  filledFormat: string | null;
  targets: ScopeDrive[];
  preview: OfficeSchedulePreview | null;
  /** Minutes before the ready-by time, until the box's own estimate comes. */
  fallbackLead: number;
  fallbackQuery: string;
  disabled?: boolean;
}) {
  const { tm, lang } = useLang();
  const set = (changes: Partial<Draft>) => onChange({ ...draft, ...changes });
  const names = weekdayNames(lang);
  const start = preview?.nextStartLocal
    ? preview.nextStartLocal.slice(11)
    : clock(minutesOf(draft.time) - fallbackLead);
  const daytime = minutesOf(draft.time) >= 8 * 60 && minutesOf(draft.time) < 18 * 60;
  const targetKnown = targets.some(
    (d) => d.path.replace(/\/+$/, "") === draft.target.replace(/\/+$/, ""),
  );
  return (
    <fieldset disabled={disabled} className="space-y-2.5">
      <label className="flex flex-wrap items-center gap-2">
        <span className="text-ink/60">{tm("Repeat")}</span>
        <select
          value={draft.freq}
          onChange={(e) => set({ freq: e.target.value as OfficeScheduleRule["freq"] })}
          className={FIELD}
        >
          <option value="daily">{tm("Daily")}</option>
          <option value="weekly">{tm("Weekly")}</option>
          <option value="monthly">{tm("Monthly")}</option>
        </select>
      </label>
      {draft.freq === "daily" && (
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={draft.weekdaysOnly}
            onChange={(e) => set({ weekdaysOnly: e.target.checked })}
          />
          {tm("Only on weekdays (Monday to Friday)")}
        </label>
      )}
      {draft.freq === "weekly" && (
        <div className="flex flex-wrap gap-1">
          {names.map((name, index) => {
            const on = draft.days.includes(index);
            return (
              <button
                key={name}
                type="button"
                aria-pressed={on}
                onClick={() =>
                  set({
                    days: on
                      ? draft.days.filter((d) => d !== index)
                      : [...draft.days, index].sort(),
                  })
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
      {draft.freq === "monthly" && (
        <label className="flex flex-wrap items-center gap-2">
          <span className="text-ink/60">{tm("Day of the month")}</span>
          <select
            value={String(draft.day)}
            onChange={(e) =>
              set({ day: e.target.value === "last" ? "last" : Number(e.target.value) })
            }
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
          value={draft.time}
          onChange={(e) => set({ time: e.target.value.slice(0, 5) || "07:00" })}
          className={FIELD}
        />
        <span className="text-ink/50">
          {tm("time of the box ({zone})").replace("{zone}", timezone)}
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
      {minutesOf(draft.time) % 5 !== 0 && (
        <div className="text-[11.5px] text-rose-700 dark:text-rose-300">
          {tm("Choose a time in steps of 5 minutes.")}
        </div>
      )}
      <label className="flex flex-wrap items-center gap-2">
        <span className="text-ink/60">{tm("Save as")}</span>
        <select
          value={draft.output}
          onChange={(e) => set({ output: e.target.value as Output })}
          className={FIELD}
        >
          {filledFormat !== null && (
            <option value="template">
              {filledFormat
                ? tm("The filled sample ({format})").replace("{format}", filledFormat.toUpperCase())
                : tm("The filled sample")}
            </option>
          )}
          <option value="docx">{tm("Report as DOCX")}</option>
          <option value="xlsx">{tm("Report as XLSX")}</option>
          <option value="pptx">{tm("Report as PPTX")}</option>
        </select>
      </label>
      {targets.length > 0 && (
        <label className="flex flex-wrap items-center gap-2">
          <span className="text-ink/60">{tm("Save to")}</span>
          <select
            value={draft.target}
            onChange={(e) => set({ target: e.target.value })}
            className={FIELD}
          >
            {!targetKnown && draft.target && (
              <option value={draft.target}>{driveName(draft.target, targets)}</option>
            )}
            {targets.map((d) => (
              <option key={d.path} value={d.path}>
                {d.name || driveName(d.path, targets)}
              </option>
            ))}
          </select>
          <span className="text-ink/50">{tm("only the drives you may use")}</span>
        </label>
      )}
      <div className="rounded-lg border border-ink/10 bg-ink/[0.03] p-2 text-[11.5px] text-ink/70">
        <div className="mb-1 text-[10.5px] font-semibold uppercase tracking-wide text-ink/40">
          {preview?.runDate
            ? tm("The next run asks (run date: {date})").replace("{date}", preview.runDate)
            : tm("The request that runs")}
        </div>
        <div className="whitespace-pre-wrap">{preview?.query || fallbackQuery}</div>
        {preview && preview.shifts.length > 0 && (
          <div className="mt-1 text-ink/60">
            {tm("Periods moved to the run: {shifts}").replace(
              "{shifts}",
              preview.shifts.map(([from, to]) => `${from} \u2192 ${to}`).join(", "),
            )}
          </div>
        )}
        <div className="mt-1 text-ink/50">
          {tm(
            "A week, month or quarter named in the request moves with each run and keeps its distance from the run's day; words like 'last week' are read from the run's day.",
          )}
        </div>
      </div>
    </fieldset>
  );
}

function SaveRule() {
  const { tm } = useLang();
  return (
    <>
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
    </>
  );
}

function PrimaryAction({
  busy,
  disabled,
  onClick,
  children,
}: {
  busy: boolean;
  disabled: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={busy || disabled}
      className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition disabled:cursor-default disabled:opacity-50"
      style={{ backgroundColor: ACCENT, color: ON_ACCENT }}
    >
      {busy ? (
        <Loader2 className="h-3.5 w-3.5 animate-spin" />
      ) : (
        <CalendarClock className="h-3.5 w-3.5" />
      )}
      {children}
    </button>
  );
}

function ErrorNote({ text }: { text: string }) {
  if (!text) return null;
  return (
    <div className="rounded-lg border border-rose-400/40 bg-rose-500/10 px-3 py-2 text-rose-800 dark:text-rose-100">
      {text}
    </div>
  );
}

/** The scheduling form of an approved task (the panel's "Schedule…" button). */
export function ScheduleButton({ view, drive }: { view: OfficeTaskView; drive: string }) {
  const { tm } = useLang();
  const { list } = useSchedules(drive);
  const [open, setOpen] = useState(false);
  const filled = view.outputs.includes("template") && view.template?.status === "filled";
  const lastSave = [...view.saves].reverse().find((save) => save.format);
  const lastTarget = [...view.saves].reverse().find((save) => save.transferred && save.path);
  const [draft, setDraft] = useState<Draft>(() =>
    draftOf(
      null,
      lastSave?.output === "template" && filled
        ? "template"
        : lastSave?.format === "xlsx" || lastSave?.format === "pptx"
          ? lastSave.format
          : filled
            ? "template"
            : "docx",
      "",
    ),
  );
  const targets = useTargets(drive, open);
  const rule = ruleOf(draft);
  const preview = usePreview({ jobId: view.jobId }, rule, open && valid(draft), drive);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [extras, setExtras] = useState<ScheduleExtras>(DEFAULT_EXTRAS);

  // The default target: where it was last saved, else the task's drive.
  useEffect(() => {
    if (draft.target || !targets.length) return;
    const saved = lastTarget?.path ?? "";
    const own = targets.find((d) => saved.startsWith(d.path.replace(/\/+$/, "") + "/"));
    const active = targets.find((d) => d.path.replace(/\/+$/, "") === drive.replace(/\/+$/, ""));
    const pick = own ?? active ?? targets[0];
    if (pick) setDraft((d) => ({ ...d, target: pick.path }));
  }, [targets, draft.target, lastTarget, drive]);

  if (!list) return null;
  if (!list.supported) {
    return list.reason === "web_account" ? (
      <div className="text-[11.5px] text-ink/50">
        {tm("Scheduling is available only in the Office AI opened from the ViVeSecBox for now.")}
      </div>
    ) : null;
  }

  // Until the box's estimate comes: 1.5 x this run, at least 15 minutes.
  const ran = view.started && view.finished ? Math.max(0, (view.finished - view.started) / 60) : 0;
  const lead = Math.ceil(Math.max(15, ran * 1.5) / 5) * 5;

  async function create() {
    setBusy(true);
    setError("");
    try {
      const made = await createOfficeSchedule({
        jobId: view.jobId,
        recurrence: rule,
        ...outputOf(draft),
        target: draft.target || undefined,
        drive: drive || undefined,
        ...extras,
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
      <ScheduleFields
        draft={draft}
        onChange={setDraft}
        timezone={list.timezone}
        filledFormat={filled ? (view.template?.format ?? "") : null}
        targets={targets}
        preview={preview}
        fallbackLead={lead}
        fallbackQuery={view.rootQuery && view.refines ? view.rootQuery : view.query}
      />
      <ScheduleExtrasFields
        value={extras}
        onChange={setExtras}
        caseRuns={list.caseRuns}
        source={{ jobId: view.jobId }}
        rule={rule}
        format={outputOf(draft).format ?? "docx"}
        drive={drive}
      />
      <SaveRule />
      <ErrorNote text={error} />
      <div className="flex flex-wrap gap-2">
        <PrimaryAction busy={busy} disabled={!valid(draft)} onClick={() => void create()}>
          {tm("Schedule")}
        </PrimaryAction>
        <button type="button" onClick={() => setOpen(false)} className={BUTTON}>
          {tm("Cancel")}
        </button>
      </div>
    </div>
  );
}

/** "Run and schedule" on a task proposal: the rule the task repeats by once you
 *  approve its first result. `onChange(null)`: start it once only. */
export function ProposalSchedule({
  proposalId,
  drive,
  sample,
  onChange,
  disabled,
}: {
  proposalId: string;
  drive: string;
  /** The proposal runs on a sample: the filled sample is offered. */
  sample: boolean;
  onChange: (choice: OfficeScheduleChoice | null) => void;
  disabled?: boolean;
}) {
  const { tm } = useLang();
  const { list } = useSchedules(drive);
  const [on, setOn] = useState(false);
  const [draft, setDraft] = useState<Draft>(() => draftOf(null, sample ? "template" : "docx", ""));
  const targets = useTargets(drive, on);
  const rule = ruleOf(draft);
  const preview = usePreview({ proposalId }, rule, on && valid(draft), drive);
  const output = sample || draft.output !== "template" ? draft.output : "docx";

  useEffect(() => {
    onChange(
      on && valid(draft)
        ? {
            recurrence: ruleOf(draft),
            ...outputOf({ ...draft, output }),
            target: draft.target || undefined,
          }
        : null,
    );
    // `onChange` is the parent's setter; the choice follows the form only
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [on, JSON.stringify(draft), output]);

  useEffect(() => {
    if (draft.target || !targets.length) return;
    const active = targets.find((d) => d.path.replace(/\/+$/, "") === drive.replace(/\/+$/, ""));
    const pick = active ?? targets[0];
    if (pick) setDraft((d) => ({ ...d, target: pick.path }));
  }, [targets, draft.target, drive]);

  if (!list?.supported) return null;
  return (
    <div className="space-y-2 rounded-lg border border-ink/10 p-2 text-[12px]">
      <label className="flex items-center gap-2 font-medium">
        <input
          type="checkbox"
          checked={on}
          disabled={disabled}
          onChange={(e) => setOn(e.target.checked)}
        />
        <CalendarClock className="h-3.5 w-3.5" />
        {tm("Run and schedule")}
      </label>
      {on && (
        <>
          <div className="text-[11.5px] text-ink/60">
            {tm("The task runs now; the schedule switches on when you approve its first result.")}
          </div>
          <ScheduleFields
            draft={{ ...draft, output }}
            onChange={setDraft}
            timezone={list.timezone}
            filledFormat={sample ? "" : null}
            targets={targets}
            preview={preview}
            fallbackLead={15}
            fallbackQuery=""
            disabled={disabled}
          />
          <SaveRule />
        </>
      )}
    </div>
  );
}

/** Tell the user what an approval did to a "Run and schedule" schedule. */
export function announceApprovedSchedules(
  schedules: (OfficeSchedule & { error: string | null })[] | undefined,
  tm: Tm,
) {
  if (!schedules?.length) return;
  for (const schedule of schedules) {
    if (schedule.error) {
      toast.error(tm("The schedule did not switch on"), {
        description: scheduleErrorText(schedule.error, tm),
      });
    } else {
      toast.success(tm("Schedule switched on"), {
        description: schedule.nextDueLocal
          ? tm("The next result is ready by {time} (time of the box).").replace(
              "{time}",
              schedule.nextDueLocal,
            )
          : undefined,
      });
    }
  }
  schedulesChanged();
}

/** Changing a schedule in the list: its rule, output and target. */
function ScheduleEditor({
  schedule,
  drive,
  timezone,
  onClose,
}: {
  schedule: OfficeSchedule;
  drive: string;
  timezone: string;
  onClose: () => void;
}) {
  const { tm } = useLang();
  const [draft, setDraft] = useState<Draft>(() =>
    draftOf(
      schedule.recurrence,
      schedule.output === "template"
        ? "template"
        : schedule.format === "xlsx" || schedule.format === "pptx"
          ? schedule.format
          : "docx",
      schedule.target ?? drive,
    ),
  );
  const targets = useTargets(drive);
  const { list } = useSchedules(drive);
  const [extras, setExtras] = useState<ScheduleExtras>(() => extrasOf(schedule));
  const rule = ruleOf(draft);
  const preview = usePreview(
    { scheduleId: schedule.scheduleId },
    rule,
    valid(draft) && schedule.state !== "awaiting_approval",
    drive,
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function save() {
    setBusy(true);
    setError("");
    try {
      await changeOfficeSchedule(
        schedule.scheduleId,
        { recurrence: rule, ...outputOf(draft), target: draft.target || undefined, ...extras },
        drive || undefined,
      );
      toast.success(tm("Schedule saved"));
      schedulesChanged();
      onClose();
    } catch (err) {
      setError(scheduleErrorText(err, tm));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mt-1.5 space-y-2.5 rounded-xl border border-ink/15 bg-ink/[0.03] p-3 text-[12px]">
      <ScheduleFields
        draft={draft}
        onChange={setDraft}
        timezone={timezone}
        filledFormat={schedule.output === "template" ? "" : null}
        targets={targets}
        preview={preview}
        fallbackLead={15}
        fallbackQuery={schedule.query}
      />
      <ScheduleExtrasFields
        value={extras}
        onChange={setExtras}
        caseRuns={list?.caseRuns ?? []}
        source={{ scheduleId: schedule.scheduleId }}
        rule={rule}
        format={outputOf(draft).format ?? "docx"}
        drive={drive}
      />
      <ErrorNote text={error} />
      <div className="flex flex-wrap gap-2">
        <PrimaryAction busy={busy} disabled={!valid(draft)} onClick={() => void save()}>
          {tm("Save the schedule")}
        </PrimaryAction>
        <button type="button" onClick={onClose} className={BUTTON}>
          {tm("Cancel")}
        </button>
      </div>
    </div>
  );
}

function ScheduleRow({
  schedule,
  drive,
  timezone,
  onOpenTask,
}: {
  schedule: OfficeSchedule;
  drive: string;
  timezone: string;
  onOpenTask?: (jobId: string) => void;
}) {
  const { tm, lang } = useLang();
  const [busy, setBusy] = useState<"" | "state" | "run" | "delete">("");
  const [confirming, setConfirming] = useState(false);
  const [editing, setEditing] = useState(false);
  const paused = schedule.state === "paused";
  const awaiting = schedule.state === "awaiting_approval";

  async function act(kind: "state" | "run" | "delete", work: () => Promise<unknown>) {
    setBusy(kind);
    try {
      await work();
      schedulesChanged();
    } catch (err) {
      toast.error(scheduleErrorText(err, tm));
      if (err instanceof AdapterError) schedulesChanged();
    } finally {
      setBusy("");
      setConfirming(false);
    }
  }

  async function runNow() {
    await act("run", async () => {
      const res = await runOfficeScheduleNow(schedule.scheduleId, drive || undefined);
      toast.success(tm("The scheduled task started"), {
        description: tm("The result appears in the task list."),
      });
      if (res.jobId) onOpenTask?.(res.jobId);
    });
  }

  const last = schedule.last;
  const lastText =
    last?.outcome === "saved" ? tm("Last run: saved") : last ? scheduleOutcomeText(last, tm) : null;
  return (
    <div className="py-2">
      <div className="flex items-start gap-2">
        <CalendarClock
          className={`mt-0.5 h-3.5 w-3.5 shrink-0 ${paused || awaiting ? "text-ink/30" : "text-brand-soft"}`}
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
          {awaiting ? (
            <div className="text-[10.5px] text-amber-800 dark:text-amber-200">
              {tm("Waiting: it switches on when you approve the first result.")}
            </div>
          ) : paused ? (
            <div className="text-[10.5px] text-amber-800 dark:text-amber-200">
              {tm("Paused: {reason}").replace(
                "{reason}",
                skipReasonText(schedule.pausedReason, tm),
              )}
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
              disabled={!!busy}
              onClick={() =>
                void act("delete", () =>
                  deleteOfficeSchedule(schedule.scheduleId, drive || undefined),
                )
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
            {!awaiting && (
              <button
                type="button"
                disabled={!!busy || !!schedule.pendingJob}
                onClick={() => void runNow()}
                className={ICON_BUTTON}
                title={
                  schedule.pendingJob
                    ? tm("The previous run of this schedule is still going.")
                    : tm("Run now (the next scheduled time stays)")
                }
                aria-label={tm("Run now (the next scheduled time stays)")}
              >
                {busy === "run" ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Zap className="h-3.5 w-3.5" />
                )}
              </button>
            )}
            <button
              type="button"
              disabled={!!busy}
              onClick={() => setEditing((e) => !e)}
              aria-pressed={editing}
              className={ICON_BUTTON}
              title={tm("Edit the schedule")}
              aria-label={tm("Edit the schedule")}
            >
              <Pencil className="h-3.5 w-3.5" />
            </button>
            {!awaiting && (
              <button
                type="button"
                disabled={!!busy}
                onClick={() =>
                  void act("state", () =>
                    setOfficeScheduleState(
                      schedule.scheduleId,
                      paused ? "active" : "paused",
                      drive || undefined,
                    ),
                  )
                }
                className={ICON_BUTTON}
                title={paused ? tm("Resume the schedule") : tm("Pause the schedule")}
                aria-label={paused ? tm("Resume the schedule") : tm("Pause the schedule")}
              >
                {busy === "state" ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : paused ? (
                  <Play className="h-3.5 w-3.5" />
                ) : (
                  <Pause className="h-3.5 w-3.5" />
                )}
              </button>
            )}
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
      {editing && (
        <ScheduleEditor
          schedule={schedule}
          drive={drive}
          timezone={timezone}
          onClose={() => setEditing(false)}
        />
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
            timezone={list.timezone}
            onOpenTask={openTask}
          />
        ))}
      </div>
    </div>
  );
}
