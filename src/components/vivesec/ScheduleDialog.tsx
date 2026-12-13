/* F2 (R-M12): the schedule dialog. One dialog for the three ways to a schedule: a
   task's "Run and schedule" (a proposal), "Schedule…" on an approved task, and
   editing a schedule in the list. It builds the box's rule (schedule-draft.ts) and
   shows the box's own preview of the next five runs, live; nothing is computed
   in the browser, so the holiday calendar and the moved days are the box's.

   The dialog is made of sections (FrequencySection, TimeSection, HolidaySection,
   EndSection, OutputSection, PreviewSection). `extraSections` places further
   sections of the caller (for example the Matrix app's case number rule, target
   folder and file name template) between the output and the preview. */

import { useEffect, useRef, useState, type ReactNode } from "react";
import { CalendarClock, Loader2, Plus, X } from "lucide-react";
import { useLang } from "./i18n";
import { ACCENT, ON_ACCENT } from "./brand";
import { Dialog } from "./admin/ui";
import { browserZone, monthNames, weekdayNames } from "./schedule-text";
import {
  UNIT_LIMITS,
  MAX_DATES,
  minutesOf,
  ruleOf,
  selectsWorkday,
  valid,
  type Draft,
  type Frequency,
  type Output,
  type Unit,
} from "./schedule-draft";
import {
  AdapterError,
  listScope,
  previewOfficeSchedule,
  type OfficeSchedulePreview,
  type OfficeScheduleRule,
  type ScopeDrive,
} from "@/lib/api/rag.functions";

type Tm = (text: string) => string;
type Set = (changes: Partial<Draft>) => void;

const BUTTON =
  "inline-flex items-center gap-1.5 rounded-lg border border-ink/15 px-2.5 py-1 text-xs transition hover:bg-ink/10 disabled:cursor-default disabled:opacity-50";
const FIELD =
  "rounded-md border border-ink/15 bg-surface-1 px-2 py-1 text-[12px] text-ink outline-none focus:border-ink/40";

type ReportFormat = Exclude<Output, "template">;
const REPORT_FORMATS: ReportFormat[] = ["docx", "xlsx", "pptx"];

export type PreviewSource = { jobId?: string; scheduleId?: string; proposalId?: string };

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

type PreviewState = {
  preview: OfficeSchedulePreview | null;
  error: unknown;
  loading: boolean;
};

/** The box's preview of the next runs by the rule being edited (live, after a short pause). */
function usePreview(
  source: PreviewSource,
  rule: OfficeScheduleRule,
  ok: boolean,
  drive: string,
): PreviewState {
  const [state, setState] = useState<PreviewState>({ preview: null, error: null, loading: false });
  const key = JSON.stringify([source, rule, ok, drive]);
  useEffect(() => {
    if (!ok) {
      setState({ preview: null, error: null, loading: false });
      return;
    }
    let cancelled = false;
    setState((s) => ({ ...s, loading: true }));
    const timer = window.setTimeout(() => {
      previewOfficeSchedule({ ...source, recurrence: rule, drive: drive || undefined })
        .then((preview) => !cancelled && setState({ preview, error: null, loading: false }))
        .catch((error) => !cancelled && setState({ preview: null, error, loading: false }));
    }, 300);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
    // `key` stands for the source, the rule and the drive
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return state;
}

function clock(minutes: number) {
  const day = ((minutes % 1440) + 1440) % 1440;
  return `${String(Math.floor(day / 60)).padStart(2, "0")}:${String(day % 60).padStart(2, "0")}`;
}

function Labelled({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="flex flex-wrap items-center gap-2">
      <span className="text-ink/60">{label}</span>
      {children}
    </label>
  );
}

function DaySelect({
  value,
  onChange,
  lastLabel,
}: {
  value: number | "last";
  onChange: (day: number | "last") => void;
  lastLabel: string;
}) {
  const { tm } = useLang();
  return (
    <select
      aria-label={tm("Day of the month")}
      value={String(value)}
      onChange={(e) => onChange(e.target.value === "last" ? "last" : Number(e.target.value))}
      className={FIELD}
    >
      {Array.from({ length: 31 }, (_, i) => (
        <option key={i + 1} value={String(i + 1)}>
          {i + 1}
        </option>
      ))}
      <option value="last">{lastLabel}</option>
    </select>
  );
}

function WorkdaySelect({ draft, set, label }: { draft: Draft; set: Set; label: string }) {
  const { tm } = useLang();
  return (
    <Labelled label={label}>
      <select
        value={draft.workday}
        onChange={(e) => set({ workday: e.target.value as "first" | "last" })}
        className={FIELD}
      >
        <option value="first">{tm("First")}</option>
        <option value="last">{tm("Last")}</option>
      </select>
    </Labelled>
  );
}

/** "Every [N] [day/week/month/quarter] from a start date", or a list of dates. */
function CustomSection({ draft, set }: { draft: Draft; set: Set }) {
  const { tm } = useLang();
  const [pending, setPending] = useState("");
  const units: [Unit, string][] = [
    ["day", tm("day(s)")],
    ["week", tm("week(s)")],
    ["month", tm("month(s)")],
    ["quarter", tm("quarter(s)")],
  ];
  const modes: ["every" | "dates", string][] = [
    ["every", tm("At a regular interval")],
    ["dates", tm("On chosen dates")],
  ];
  const add = () => {
    if (!pending || draft.dates.includes(pending) || draft.dates.length >= MAX_DATES) return;
    set({ dates: [...draft.dates, pending].sort() });
    setPending("");
  };
  return (
    <div className="space-y-2.5">
      <div className="flex flex-wrap gap-3">
        {modes.map(([value, label]) => (
          <label key={value} className="flex items-center gap-1.5">
            <input
              type="radio"
              name="schedule-custom"
              checked={draft.custom === value}
              onChange={() => set({ custom: value })}
            />
            {label}
          </label>
        ))}
      </div>
      {draft.custom === "every" ? (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-ink/60">{tm("Every")}</span>
            <input
              type="number"
              min={1}
              max={UNIT_LIMITS[draft.unit]}
              value={draft.every || ""}
              aria-label={tm("Every")}
              onChange={(e) => set({ every: Number(e.target.value) })}
              className={`${FIELD} w-16`}
            />
            <select
              value={draft.unit}
              aria-label={tm("Unit")}
              onChange={(e) => set({ unit: e.target.value as Unit })}
              className={FIELD}
            >
              {units.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </div>
          <Labelled label={tm("Starting on")}>
            <input
              type="date"
              value={draft.start}
              onChange={(e) => set({ start: e.target.value })}
              className={FIELD}
            />
          </Labelled>
        </>
      ) : (
        <div className="space-y-1.5">
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="date"
              value={pending}
              aria-label={tm("Date")}
              onChange={(e) => setPending(e.target.value)}
              className={FIELD}
            />
            <button type="button" onClick={add} disabled={!pending} className={BUTTON}>
              <Plus className="h-3.5 w-3.5" />
              {tm("Add date")}
            </button>
          </div>
          {draft.dates.length > 0 && (
            <div className="flex flex-wrap gap-1">
              {draft.dates.map((date) => (
                <span
                  key={date}
                  className="inline-flex items-center gap-1 rounded-full border border-ink/15 px-2 py-0.5 text-[11px]"
                >
                  {date}
                  <button
                    type="button"
                    aria-label={tm("Remove the date")}
                    onClick={() => set({ dates: draft.dates.filter((d) => d !== date) })}
                    className="text-ink/45 hover:text-ink"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </span>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function FrequencySection({ draft, set }: { draft: Draft; set: Set }) {
  const { tm, lang } = useLang();
  const names = weekdayNames(lang);
  const longNames = weekdayNames(lang, "long");
  const months = monthNames(lang);
  const frequencies: [Frequency, string][] = [
    ["once", tm("Once")],
    ["daily", tm("Daily")],
    ["weekdays", tm("Weekdays (Monday to Friday)")],
    ["weekly", tm("Weekly")],
    ["monthly", tm("Monthly")],
    ["quarterly", tm("Quarterly")],
    ["yearly", tm("Yearly")],
    ["custom", tm("Custom")],
  ];
  return (
    <div className="space-y-2.5">
      <Labelled label={tm("Repeat")}>
        <select
          value={draft.freq}
          onChange={(e) => set({ freq: e.target.value as Frequency })}
          className={FIELD}
        >
          {frequencies.map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </Labelled>

      {draft.freq === "once" && (
        <Labelled label={tm("Date")}>
          <input
            type="date"
            value={draft.date}
            onChange={(e) => set({ date: e.target.value })}
            className={FIELD}
          />
        </Labelled>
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
        <>
          <Labelled label={tm("Which day")}>
            <select
              value={draft.monthly}
              onChange={(e) => set({ monthly: e.target.value as Draft["monthly"] })}
              className={FIELD}
            >
              <option value="day">{tm("A day of the month")}</option>
              <option value="nth">
                {tm("A weekday of the month (first Monday, last Friday)")}
              </option>
              <option value="workday">{tm("A working day of the month")}</option>
            </select>
          </Labelled>
          {draft.monthly === "day" && (
            <Labelled label={tm("Day of the month")}>
              <DaySelect
                value={draft.day}
                onChange={(day) => set({ day })}
                lastLabel={tm("Last day of the month")}
              />
            </Labelled>
          )}
          {draft.monthly === "nth" && (
            <div className="flex flex-wrap items-center gap-2">
              <select
                aria-label={tm("Which one")}
                value={String(draft.nth)}
                onChange={(e) =>
                  set({ nth: e.target.value === "last" ? "last" : Number(e.target.value) })
                }
                className={FIELD}
              >
                <option value="1">{tm("First")}</option>
                <option value="2">{tm("Second")}</option>
                <option value="3">{tm("Third")}</option>
                <option value="4">{tm("Fourth")}</option>
                <option value="last">{tm("Last")}</option>
              </select>
              <select
                aria-label={tm("Day of the week")}
                value={String(draft.weekday)}
                onChange={(e) => set({ weekday: Number(e.target.value) })}
                className={FIELD}
              >
                {longNames.map((name, index) => (
                  <option key={name} value={String(index)}>
                    {name}
                  </option>
                ))}
              </select>
            </div>
          )}
          {draft.monthly === "workday" && (
            <WorkdaySelect draft={draft} set={set} label={tm("Working day of the month")} />
          )}
        </>
      )}

      {draft.freq === "quarterly" && (
        <>
          <Labelled label={tm("Which day")}>
            <select
              value={draft.quarterly}
              onChange={(e) => set({ quarterly: e.target.value as Draft["quarterly"] })}
              className={FIELD}
            >
              <option value="workday">{tm("A working day of the quarter")}</option>
              <option value="day_of_quarter">{tm("A day of the quarter")}</option>
              <option value="month_day">{tm("A day of a month of the quarter")}</option>
            </select>
          </Labelled>
          {draft.quarterly === "workday" && (
            <WorkdaySelect draft={draft} set={set} label={tm("Working day of the quarter")} />
          )}
          {draft.quarterly === "day_of_quarter" && (
            <Labelled label={tm("Day of the quarter")}>
              <select
                value={String(draft.dayOfQuarter)}
                onChange={(e) =>
                  set({
                    dayOfQuarter: e.target.value === "last" ? "last" : Number(e.target.value),
                  })
                }
                className={FIELD}
              >
                {Array.from({ length: 92 }, (_, i) => (
                  <option key={i + 1} value={String(i + 1)}>
                    {i + 1}
                  </option>
                ))}
                <option value="last">{tm("Last day of the quarter")}</option>
              </select>
            </Labelled>
          )}
          {draft.quarterly === "month_day" && (
            <div className="flex flex-wrap items-center gap-2">
              <select
                aria-label={tm("Month of the quarter")}
                value={String(draft.quarterMonth)}
                onChange={(e) => set({ quarterMonth: Number(e.target.value) })}
                className={FIELD}
              >
                <option value="1">{tm("First month of the quarter")}</option>
                <option value="2">{tm("Second month of the quarter")}</option>
                <option value="3">{tm("Third month of the quarter")}</option>
              </select>
              <DaySelect
                value={draft.day}
                onChange={(day) => set({ day })}
                lastLabel={tm("Last day of the month")}
              />
            </div>
          )}
        </>
      )}

      {draft.freq === "yearly" && (
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label={tm("Month")}
            value={String(draft.month)}
            onChange={(e) => set({ month: Number(e.target.value) })}
            className={FIELD}
          >
            {months.map((name, index) => (
              <option key={name} value={String(index + 1)}>
                {name}
              </option>
            ))}
          </select>
          <DaySelect
            value={draft.day}
            onChange={(day) => set({ day })}
            lastLabel={tm("Last day of the month")}
          />
        </div>
      )}

      {draft.freq === "custom" && <CustomSection draft={draft} set={set} />}
    </div>
  );
}

function TimeSection({
  draft,
  set,
  timezone,
  start,
}: {
  draft: Draft;
  set: Set;
  timezone: string;
  start: string;
}) {
  const { tm } = useLang();
  const daytime = minutesOf(draft.time) >= 8 * 60 && minutesOf(draft.time) < 18 * 60;
  return (
    <div className="space-y-1.5">
      <Labelled label={tm("Ready by")}>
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
        {browserZone() && browserZone() !== timezone && (
          <span className="text-ink/50">
            {tm("Your browser is in {zone}: enter the time in the box's time zone.").replace(
              "{zone}",
              browserZone(),
            )}
          </span>
        )}
      </Labelled>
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
    </div>
  );
}

function HolidaySection({ draft, set }: { draft: Draft; set: Set }) {
  const { tm } = useLang();
  // A first or last working day is a working day already: nothing to decide.
  if (selectsWorkday(draft)) return null;
  return (
    <Labelled label={tm("If the day is not a working day")}>
      <select
        value={draft.holiday}
        onChange={(e) => set({ holiday: e.target.value as Draft["holiday"] })}
        className={FIELD}
      >
        <option value="none">{tm("Run anyway")}</option>
        <option value="previous">{tm("Run on the previous working day")}</option>
        <option value="next">{tm("Run on the next working day")}</option>
        <option value="skip">{tm("Skip that run")}</option>
      </select>
    </Labelled>
  );
}

function EndSection({ draft, set }: { draft: Draft; set: Set }) {
  const { tm } = useLang();
  // A single date has no end to choose.
  if (draft.freq === "once") return null;
  return (
    <div className="flex flex-wrap items-center gap-2">
      <span className="text-ink/60">{tm("Ends")}</span>
      <select
        value={draft.endType}
        aria-label={tm("Ends")}
        onChange={(e) => set({ endType: e.target.value as Draft["endType"] })}
        className={FIELD}
      >
        <option value="never">{tm("Never")}</option>
        <option value="until">{tm("On a date")}</option>
        <option value="count">{tm("After a number of runs")}</option>
      </select>
      {draft.endType === "until" && (
        <input
          type="date"
          value={draft.endDate}
          aria-label={tm("Last day")}
          onChange={(e) => set({ endDate: e.target.value })}
          className={FIELD}
        />
      )}
      {draft.endType === "count" && (
        <input
          type="number"
          min={1}
          value={draft.endCount || ""}
          aria-label={tm("Number of runs")}
          onChange={(e) => set({ endCount: Number(e.target.value) })}
          className={`${FIELD} w-20`}
        />
      )}
    </div>
  );
}

function OutputSection({
  draft,
  set,
  filledFormat,
  targets,
  formats,
}: {
  draft: Draft;
  set: Set;
  /** The filled sample's format when the task gives one ("template" offered). */
  filledFormat: string | null;
  targets: ScopeDrive[];
  formats: ReportFormat[];
}) {
  const { tm } = useLang();
  const targetKnown = targets.some(
    (d) => d.path.replace(/\/+$/, "") === draft.target.replace(/\/+$/, ""),
  );
  return (
    <>
      <Labelled label={tm("Save as")}>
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
          {formats.includes("docx") && <option value="docx">{tm("Report as DOCX")}</option>}
          {formats.includes("xlsx") && <option value="xlsx">{tm("Report as XLSX")}</option>}
          {formats.includes("pptx") && <option value="pptx">{tm("Report as PPTX")}</option>}
        </select>
      </Labelled>
      {targets.length > 0 && (
        <Labelled label={tm("Save to")}>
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
        </Labelled>
      )}
    </>
  );
}

function previewErrorText(error: unknown, tm: Tm): string {
  if (error instanceof AdapterError && error.code === "invalid_recurrence") {
    return `${tm("This rule has no run ahead or is not valid: check the dates and the end.")} ${error.message}`;
  }
  return tm("The preview could not be made.");
}

function PreviewSection({
  state,
  fallbackQuery,
  complete,
}: {
  state: PreviewState;
  fallbackQuery: string;
  complete: boolean;
}) {
  const { tm, lang } = useLang();
  const { preview, error, loading } = state;
  const names = weekdayNames(lang);
  const query = preview?.query || fallbackQuery;
  return (
    <div className="space-y-2 rounded-lg border border-ink/10 bg-ink/[0.03] p-2 text-[11.5px] text-ink/70">
      <div className="flex items-center gap-2 text-[10.5px] font-semibold uppercase tracking-wide text-ink/40">
        {tm("The next 5 runs")}
        {loading && <Loader2 className="h-3 w-3 animate-spin" />}
      </div>
      {!complete ? (
        <div>{tm("Fill in the fields to see the next runs.")}</div>
      ) : error ? (
        <div className="text-rose-700 dark:text-rose-300">{previewErrorText(error, tm)}</div>
      ) : preview ? (
        preview.runs.length === 0 ? (
          <div>{tm("No run is left by this rule.")}</div>
        ) : (
          <ol className="space-y-0.5" aria-label={tm("The next 5 runs")}>
            {preview.runs.map((run) => (
              <li key={run.local} className="flex flex-wrap items-baseline gap-x-2">
                <span className="w-24 shrink-0 tabular-nums text-ink">{run.date}</span>
                <span className="w-10 shrink-0 text-ink/60">{names[run.weekday]}</span>
                <span className="tabular-nums">{run.local.slice(11)}</span>
                {run.movedFrom && (
                  <span className="text-amber-800 dark:text-amber-200">
                    {tm("moved from {date}").replace("{date}", run.movedFrom)}
                  </span>
                )}
              </li>
            ))}
          </ol>
        )
      ) : null}
      {query && (
        <div className="border-t border-ink/10 pt-2">
          <div className="mb-1 text-[10.5px] font-semibold uppercase tracking-wide text-ink/40">
            {preview?.runDate
              ? tm("The next run asks (run date: {date})").replace("{date}", preview.runDate)
              : tm("The request that runs")}
          </div>
          <div className="whitespace-pre-wrap">{query}</div>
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
      )}
    </div>
  );
}

export function ScheduleDialog({
  title,
  initial,
  drive,
  timezone,
  filledFormat,
  targetHint,
  previewSource,
  previewEnabled = true,
  confirmLabel,
  busy,
  error,
  onConfirm,
  onCancel,
  fallbackLead,
  fallbackQuery,
  notes,
  extraSections,
  formats = REPORT_FORMATS,
}: {
  title: string;
  initial: Draft;
  drive: string;
  timezone: string;
  filledFormat: string | null;
  /** The drive path to save to by default: the drive containing it, else the task's drive. */
  targetHint?: string;
  previewSource: PreviewSource;
  previewEnabled?: boolean;
  confirmLabel: string;
  busy: boolean;
  /** A refusal of the call the dialog's button started, in words. */
  error: string;
  onConfirm: (draft: Draft) => void;
  onCancel: () => void;
  /** Minutes before the ready-by time, until the box's own estimate comes. */
  fallbackLead: number;
  fallbackQuery: string;
  /** Text under the sections (what is saved by itself, and when). */
  notes?: ReactNode;
  /** Sections of the caller, between the output and the preview (a function gets the
   *  form's state). */
  extraSections?: ReactNode | ((draft: Draft) => ReactNode);
  /** The report formats offered (the Matrix makes no XLSX). */
  formats?: ReportFormat[];
}) {
  const { tm } = useLang();
  const [draft, setDraft] = useState<Draft>(initial);
  const set: Set = (changes) => setDraft((d) => ({ ...d, ...changes }));
  const targets = useTargets(drive);
  const complete = valid(draft);
  const state = usePreview(previewSource, ruleOf(draft), previewEnabled && complete, drive);
  const hint = useRef(targetHint ?? drive);
  hint.current = targetHint ?? drive;

  // The default target: where it was last saved, else the task's drive.
  useEffect(() => {
    if (draft.target || !targets.length) return;
    const saved = hint.current.replace(/\/+$/, "");
    const own = targets.find((d) => saved.startsWith(d.path.replace(/\/+$/, "") + "/"));
    const active = targets.find((d) => d.path.replace(/\/+$/, "") === saved);
    const pick = own ?? active ?? targets[0];
    if (pick) setDraft((d) => ({ ...d, target: pick.path }));
  }, [targets, draft.target]);

  const start = state.preview?.nextStartLocal
    ? state.preview.nextStartLocal.slice(11)
    : clock(minutesOf(draft.time) - fallbackLead);

  return (
    <Dialog
      title={title}
      wide
      onClose={busy ? () => undefined : onCancel}
      footer={
        <>
          <button
            type="button"
            onClick={() => onConfirm(draft)}
            disabled={busy || !complete}
            className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition disabled:cursor-default disabled:opacity-50"
            style={{ backgroundColor: ACCENT, color: ON_ACCENT }}
          >
            {busy ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <CalendarClock className="h-3.5 w-3.5" />
            )}
            {confirmLabel}
          </button>
          <button type="button" onClick={onCancel} disabled={busy} className={BUTTON}>
            {tm("Cancel")}
          </button>
        </>
      }
    >
      <fieldset disabled={busy} className="space-y-3 text-[12px]">
        <FrequencySection draft={draft} set={set} />
        <TimeSection draft={draft} set={set} timezone={timezone} start={start} />
        <HolidaySection draft={draft} set={set} />
        <EndSection draft={draft} set={set} />
        <OutputSection
          draft={draft}
          set={set}
          filledFormat={filledFormat}
          targets={targets}
          formats={formats}
        />
        {typeof extraSections === "function" ? extraSections(draft) : extraSections}
        <PreviewSection state={state} fallbackQuery={fallbackQuery} complete={complete} />
        {notes}
      </fieldset>
      {error && (
        <div
          role="alert"
          className="rounded-lg border border-rose-400/40 bg-rose-500/10 px-3 py-2 text-[12px] text-rose-800 dark:text-rose-100"
        >
          {error}
        </div>
      )}
    </Dialog>
  );
}
