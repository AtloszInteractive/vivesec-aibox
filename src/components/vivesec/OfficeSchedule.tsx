/* F2 (R-M12): scheduling an office task, and the user's schedules in the task
   list.

   The box decides everything that matters: who may schedule (ViVeSecBox
   users), the drives a run may read and the drive it may save to (computed
   again at each run), when it starts and what is saved. This module offers the
   rule, shows the box's answer (the next run's request with its periods moved)
   and words its refusals. Times are the box's own (its zone is shown), never
   the browser's. */

import { useCallback, useEffect, useState } from "react";
import { CalendarClock, Loader2, Pause, Pencil, Play, Trash2, Zap } from "lucide-react";
import { toast } from "sonner";
import { useLang } from "./i18n";
import { ACCENT } from "./brand";
import { boxTimeText, ruleText, scheduleOutcomeText, skipReasonText } from "./schedule-text";
import { ScheduleDialog } from "./ScheduleDialog";
import { draftOf, ruleOf, type Draft } from "./schedule-draft";
import { ScheduleExtrasFields } from "./ScheduleExtras";
import { DEFAULT_EXTRAS, extrasOf } from "./schedule-extras";
import {
  AdapterError,
  changeOfficeSchedule,
  createOfficeSchedule,
  deleteOfficeSchedule,
  listOfficeSchedules,
  runOfficeScheduleNow,
  setOfficeScheduleState,
  type OfficeSchedule,
  type OfficeScheduleChoice,
  type OfficeScheduleList,
  type OfficeTaskView,
  type ScheduleExtras,
} from "@/lib/api/rag.functions";

type Tm = (text: string) => string;

const BUTTON =
  "inline-flex items-center gap-1.5 rounded-lg border border-ink/15 px-2.5 py-1 text-xs transition hover:bg-ink/10 disabled:cursor-default disabled:opacity-50";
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

function outputOf(draft: Draft): Pick<OfficeScheduleChoice, "output" | "format"> {
  return draft.output === "template"
    ? { output: "template" }
    : { output: "report", format: draft.output };
}

function choiceOf(draft: Draft, extras: ScheduleExtras = {}): OfficeScheduleChoice {
  return {
    recurrence: ruleOf(draft),
    ...outputOf(draft),
    target: draft.target || undefined,
    ...extras,
  };
}

/** The Matrix makes reports as DOCX or PPTX (no filled sample, no XLSX). */
const MATRIX_FORMATS: ("docx" | "pptx")[] = ["docx", "pptx"];

/** The dialog's section of the case-number rule, the folder, the file name and the
 *  notice (ScheduleExtras.tsx), on the form's current rule and format. */
function extrasSection(
  extras: ScheduleExtras,
  setExtras: (value: ScheduleExtras) => void,
  caseRuns: ("same" | "new")[],
  source: { jobId?: string; scheduleId?: string },
  drive: string,
) {
  return function ExtrasSection(draft: Draft) {
    return (
      <ScheduleExtrasFields
        value={extras}
        onChange={setExtras}
        caseRuns={caseRuns}
        source={source}
        rule={ruleOf(draft)}
        format={outputOf(draft).format ?? "docx"}
        drive={drive}
      />
    );
  };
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

/** The scheduling dialog of an approved task (the panel's "Schedule…" button). */
export function ScheduleButton({ view, drive }: { view: OfficeTaskView; drive: string }) {
  const { tm } = useLang();
  const { list } = useSchedules(drive);
  const [open, setOpen] = useState(false);
  const filled = view.outputs.includes("template") && view.template?.status === "filled";
  const lastSave = [...view.saves].reverse().find((save) => save.format);
  const lastTarget = [...view.saves].reverse().find((save) => save.transferred && save.path);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [extras, setExtras] = useState<ScheduleExtras>(DEFAULT_EXTRAS);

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

  async function create(draft: Draft) {
    setBusy(true);
    setError("");
    try {
      const made = await createOfficeSchedule({
        jobId: view.jobId,
        ...choiceOf(draft, extras),
        drive: drive || undefined,
      });
      toast.success(tm("Task scheduled"), {
        description: made.nextDueLocal
          ? tm("The next result is ready by {time}.").replace(
              "{time}",
              boxTimeText(made.nextDueLocal, made.timezone, made.nextDue, tm),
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

  return (
    <>
      <button
        type="button"
        onClick={() => {
          setError("");
          setOpen(true);
        }}
        className={BUTTON}
      >
        <CalendarClock className="h-3.5 w-3.5" />
        {tm("Schedule…")}
      </button>
      {open && (
        <ScheduleDialog
          title={tm("Schedule the task")}
          initial={draftOf(
            null,
            lastSave?.output === "template" && filled
              ? "template"
              : lastSave?.format === "xlsx" || lastSave?.format === "pptx"
                ? lastSave.format
                : filled
                  ? "template"
                  : "docx",
            "",
          )}
          drive={drive}
          timezone={list.timezone}
          filledFormat={filled ? (view.template?.format ?? "") : null}
          targetHint={lastTarget?.path ?? drive}
          previewSource={{ jobId: view.jobId }}
          confirmLabel={tm("Schedule")}
          busy={busy}
          error={error}
          onConfirm={(draft) => void create(draft)}
          onCancel={() => setOpen(false)}
          fallbackLead={lead}
          fallbackQuery={view.rootQuery && view.refines ? view.rootQuery : view.query}
          notes={<SaveRule />}
          formats={list.kind === "matrix" ? MATRIX_FORMATS : undefined}
          extraSections={extrasSection(
            extras,
            setExtras,
            list.caseRuns,
            { jobId: view.jobId },
            drive,
          )}
        />
      )}
    </>
  );
}

/** "Run and schedule" beside a task proposal's "Start the task": the dialog builds the
 *  rule the task repeats by once you approve its first result. `onRun` starts the
 *  proposal with it and says whether it started (the dialog closes then); `error` is
 *  the card's own refusal, shown in the dialog while it is open. Nothing where the
 *  box does not schedule for this user. */
export function RunAndScheduleButton({
  proposalId,
  drive,
  sample,
  disabled,
  error,
  onRun,
}: {
  proposalId: string;
  drive: string;
  /** The proposal runs on a sample: the filled sample is offered. */
  sample: boolean;
  disabled?: boolean;
  error?: string;
  onRun: (choice: OfficeScheduleChoice) => Promise<boolean>;
}) {
  const { tm } = useLang();
  const { list } = useSchedules(drive);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [extras, setExtras] = useState<ScheduleExtras>(DEFAULT_EXTRAS);
  if (!list?.supported) return null;

  async function run(draft: Draft) {
    setBusy(true);
    try {
      const output = sample || draft.output !== "template" ? draft.output : "docx";
      if (await onRun(choiceOf({ ...draft, output }, extras))) setOpen(false);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        disabled={disabled}
        className={BUTTON}
        style={{ borderColor: ACCENT }}
      >
        <CalendarClock className="h-3.5 w-3.5" />
        {tm("Run and schedule")}
      </button>
      {open && (
        <ScheduleDialog
          title={tm("Run and schedule")}
          initial={draftOf(null, sample ? "template" : "docx", "")}
          drive={drive}
          timezone={list.timezone}
          filledFormat={sample ? "" : null}
          targetHint={drive}
          previewSource={{ proposalId }}
          confirmLabel={tm("Run and schedule")}
          busy={busy}
          error={error ?? ""}
          onConfirm={(draft) => void run(draft)}
          onCancel={() => setOpen(false)}
          fallbackLead={15}
          fallbackQuery=""
          extraSections={extrasSection(extras, setExtras, list.caseRuns, {}, drive)}
          notes={
            <>
              <div className="text-[11.5px] text-ink/60">
                {tm(
                  "The task runs now; the schedule switches on when you approve its first result.",
                )}
              </div>
              <SaveRule />
            </>
          }
        />
      )}
    </>
  );
}

/** What the start of a proposal with a schedule did: the schedule is kept until the
 *  first result is approved, or it was refused (the task runs anyway). */
export function announceProposalSchedule(
  sub: { schedule?: OfficeSchedule | null; scheduleError?: string | null },
  tm: Tm,
) {
  if (sub.scheduleError) {
    toast.error(tm("The task started, but the schedule was not kept"), {
      description: scheduleErrorText(sub.scheduleError, tm),
    });
  } else if (sub.schedule) {
    toast.success(tm("Task started and scheduled"), {
      description: tm("The schedule switches on when you approve the first result."),
    });
    schedulesChanged();
  }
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
          ? tm("The next result is ready by {time}.").replace(
              "{time}",
              boxTimeText(schedule.nextDueLocal, schedule.timezone, schedule.nextDue, tm),
            )
          : undefined,
      });
    }
  }
  schedulesChanged();
}

/** Changing a schedule in the list: its rule, output and target, in the dialog. */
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
  const { list } = useSchedules(drive);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [extras, setExtras] = useState<ScheduleExtras>(() => extrasOf(schedule));

  async function save(draft: Draft) {
    setBusy(true);
    setError("");
    try {
      await changeOfficeSchedule(schedule.scheduleId, choiceOf(draft, extras), drive || undefined);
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
    <ScheduleDialog
      title={tm("Edit the schedule")}
      initial={draftOf(
        schedule.recurrence,
        schedule.output === "template"
          ? "template"
          : schedule.format === "xlsx" || schedule.format === "pptx"
            ? schedule.format
            : "docx",
        schedule.target ?? drive,
      )}
      drive={drive}
      timezone={timezone}
      filledFormat={schedule.output === "template" ? "" : null}
      previewSource={{ scheduleId: schedule.scheduleId }}
      previewEnabled={schedule.state !== "awaiting_approval"}
      confirmLabel={tm("Save the schedule")}
      busy={busy}
      error={error}
      onConfirm={(draft) => void save(draft)}
      onCancel={onClose}
      fallbackLead={15}
      fallbackQuery={schedule.query}
      formats={schedule.kind === "matrix" ? MATRIX_FORMATS : undefined}
      extraSections={extrasSection(
        extras,
        setExtras,
        list?.caseRuns ?? [],
        { scheduleId: schedule.scheduleId },
        drive,
      )}
    />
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
          <div className="text-[10.5px] text-ink/50">
            {ruleText(schedule.recurrence, lang, tm, timezone)}
          </div>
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
                  .replace(
                    "{time}",
                    boxTimeText(schedule.nextDueLocal, timezone, schedule.nextDue, tm),
                  )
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
