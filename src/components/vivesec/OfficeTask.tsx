/* E30 office agent in the UI (A9): a task on a chosen work pack (A8) and the
   proposal of one from a chat message (A8b).

   The box decides the scope, runs the task and writes the draft; this module
   only offers what the box lists, shows the draft as it came and words the
   box's refusals. Figures are never recomputed or rounded here: a number is
   shown with its own digits, only grouped and with the report language's
   decimal mark. Nothing is saved before the user approved the draft. */

import { createContext, useCallback, useContext, useEffect, useId, useRef, useState } from "react";
import {
  AlertTriangle,
  Briefcase,
  Check,
  ChevronLeft,
  ChevronRight,
  CircleDashed,
  Download,
  FileSpreadsheet,
  FileText,
  Folder,
  FolderOpen,
  Loader2,
  MessageSquare,
  MinusCircle,
  Plus,
  Presentation,
  Square,
  X,
  XCircle,
} from "lucide-react";
import { toast } from "sonner";
import { shutdownSourceText } from "@/lib/rag/box-shutdown";
import { requestedFormat } from "@/lib/requested-format";
import { useLang, type Lang } from "./i18n";
import { formatDateTime } from "./date-format";
import { ACCENT, ACCENT_TEXT, ON_ACCENT } from "./brand";
import { DriveTag } from "./drive-scope";
import {
  RunAndScheduleButton,
  ScheduleButton,
  announceApprovedSchedules,
  announceProposalSchedule,
} from "./OfficeSchedule";
import { lateText, scheduleOutcomeText } from "./schedule-text";
import {
  SampleOptions,
  SampleSuggestion,
  SampleSummary,
  SampleToggle,
  TemplateResultBox,
} from "./OfficeSample";
import {
  canBeSample,
  pathName,
  predictSample,
  sameSample,
  sampleParam,
  type SampleChoice,
} from "./office-template";
import {
  AdapterError,
  answerOfficeTask,
  approveOfficeTask,
  cancelRagJob,
  dismissOfficeProposal,
  downloadGenerated,
  getOfficeTask,
  listDriveChildren,
  listScope,
  openDriveDocument,
  previewOfficeTask,
  refineOfficeTask,
  saveOfficeTask,
  startOfficeProposal,
  suggestOfficeTask,
  type ChatProfile,
  type AdapterTaskEstimate,
  type OfficeCoverage,
  type OfficeOffer as OfficeOfferInfo,
  type OfficeProposal,
  type OfficeRunChoice,
  type OfficeSaveResult,
  type OfficeTaskQuestion,
  type OfficeTaskSave,
  type OfficeTaskSubmission,
  type OfficeScheduleChoice,
  type OfficeTaskView,
  type ScopeDrive,
  type SuggestedSample,
  type TaskSample,
} from "@/lib/api/rag.functions";

type Tm = (text: string) => string;

/* ---------- Limits the box enforces (office_task.py); checked here only to
   keep the form from sending what would be refused anyway. ---------- */
const MAX_ITEMS = 200;
const MAX_QUERY = 4000;
const MAX_PARAMS = 20;
const MAX_PARAM_NAME = 64;
const MAX_PARAM_VALUE = 1000;
const POLL_MS = 2_000;
const PREVIEW_ROWS = 300;
/** The parameter names the box recognises in a request (office_suggest). */
const KNOWN_PARAMS = ["reference_date", "exchange_rate", "hourly_rate"];

export type WorkPack = { folders: string[]; files: string[] };
export type ParamRow = { name: string; value: string };
export const EMPTY_PACK: WorkPack = { folders: [], files: [] };

export function packSize(pack: WorkPack) {
  return pack.folders.length + pack.files.length;
}

/** The parameter rows as the request sends them (blank names dropped). */
export function paramsDict(rows: ParamRow[]): Record<string, string> {
  const out: Record<string, string> = {};
  for (const row of rows) {
    const name = row.name.trim();
    if (name) out[name] = row.value.trim();
  }
  return out;
}

/* ---------- What the chat and the results column need from the app ---------- */
export type OfficeContextValue = {
  enabled: boolean;
  drive: string;
  lang: Lang;
  conversationId: string | null;
  /** The chat profile of the conversation: a task reads its history under it (R-M7). */
  profile?: ChatProfile;
  /** The search scope (R-K5): the drives a suggestion and a task may use; absent = all granted. */
  drives?: string[];
  /** A task was started (from the composer or a proposal): chat card + job. */
  onStarted: (sub: OfficeTaskSubmission, query: string) => void;
  /** An answered question continues in a new job: list it (in place of the
   *  answered one, `continues`) and open it. */
  onContinued: (
    sub: OfficeTaskSubmission,
    query: string,
    title?: string,
    continues?: string,
  ) => void;
  /** A result was refined (R-M9): the message and the new task go into the chat;
   *  `title` is the refined task's own and `refines` its job (R-M13). */
  onRefined: (sub: OfficeTaskSubmission, query: string, title?: string, refines?: string) => void;
  /** A forced suggestion made a proposal: show it in the chat (with the sample
   *  the chat answer was written on, E32 S6). */
  onProposal: (proposal: OfficeProposal, sample?: string) => void;
  /** A proposal that stood instead of the answer was dismissed: answer it as chat. */
  onDismissed: (query: string) => void;
  openTask: (jobId: string) => void;
  /** Open the composer's work pack with this request, for the files to be chosen. */
  openWorkPack: (query: string) => void;
  onPurpose: () => void;
};

const OfficeContext = createContext<OfficeContextValue>({
  enabled: false,
  drive: "",
  lang: "EN",
  conversationId: null,
  onStarted: () => {},
  onContinued: () => {},
  onRefined: () => {},
  onProposal: () => {},
  onDismissed: () => {},
  openTask: () => {},
  openWorkPack: () => {},
  onPurpose: () => {},
});

export const OfficeProvider = OfficeContext.Provider;

export function useOffice() {
  return useContext(OfficeContext);
}

/* ---------- The box's refusals, in words ---------- */

const NO_ROOM = "No rooms are assigned to you yet. Ask the administrator for access.";

/** True when the box asked for (or refused) the purpose of the request. */
export function isPurposeError(err: unknown) {
  const code = err instanceof AdapterError ? err.code : undefined;
  const message = err instanceof Error ? err.message : String(err ?? "");
  return /purpose_(required|invalid)|case_numbering_off/.test(`${code ?? ""} ${message}`);
}

/** The text of an error code of a task (refusal or a failed job). */
function codeText(code: string, status: number | undefined, tm: Tm): string | null {
  switch (code) {
    case "office_agent_off":
      return tm("The office agent is not switched on on this box.");
    case "invalid_path":
      return tm("A folder or file path is not valid.");
    case "invalid_task":
      return tm("The task request is not valid.");
    case "empty":
      return status === 422
        ? tm("The chosen folders hold no file the task can read.")
        : tm("The request or the answer is empty.");
    case "too_many_items":
      return tm("Too many folders and files: choose at most {n}.").replace(
        "{n}",
        String(MAX_ITEMS),
      );
    case "invalid_params":
      return tm("A parameter is not valid: at most 20, with short names and values.");
    case "query_too_long":
      return tm("The request is too long.");
    case "out_of_scope":
      return tm("A folder or file is outside the rooms you may use.");
    case "missing":
      return tm("Some of the chosen files or folders do not exist or could not be fetched.");
    case "queue_full":
      return tm("Too many of your tasks are waiting. Try again when one has finished.");
    case "box_shutting_down":
      return tm(shutdownSourceText());
    case "source_unavailable":
      return tm("The files cannot be reached right now. Try again later.");
    case "too_many_files":
      return tm("The chosen folders hold more files than a task may read.");
    case "too_many_batches":
      return tm(
        "The selection is too large even in batches. Narrow it to a subfolder or a file type.",
      );
    case "not_batchable":
      return tm(
        "The results of this request cannot be combined over batches: read only the first files or narrow the selection.",
      );
    case "invalid_run":
    case "invalid_types":
      return tm("The way the task should read the files is not valid.");
    case "too_large":
    case "file_too_large":
      return tm("The chosen files are larger than a task may read.");
    case "extract_unavailable":
      return tm("The files could not be read right now. Try again later.");
    case "load_failed":
      return tm("A table of the chosen files could not be loaded for the task.");
    case "internal_error":
      return tm(
        "The task stopped on an internal error of the box. Try again; if it happens again, tell your administrator.",
      );
    case "no_question":
    case "answered":
      return tm("This question has already been answered.");
    case "unknown_question":
      return tm("The box did not recognise the question of this answer.");
    case "no_draft":
      return tm("There is no result to approve yet.");
    case "not_approved":
      return tm("Approve the result before saving it.");
    case "model_off":
      return tm("The language model is not available right now. Try again later.");
    case "cancelled":
      return tm("The task was stopped.");
    case "user access locked":
      return tm("Your access is locked.");
    case "query log unavailable":
      return tm("The box cannot log the request right now, so it does not run it.");
    case "invalid_sample":
      return tm("The sample is not valid: name one file or one library template.");
    case "not_a_file":
      return tm("The sample must be a file, not a folder.");
    case "library_unavailable":
      return tm("This box has no template library.");
    case "template_not_visible":
      return tm("You may not use this template.");
    case "template_not_found":
      return tm("The template was not found: it may have been removed from the library.");
    case "library_unreadable":
      return tm("The template library cannot be read right now. Try again later.");
    case "output_unavailable":
      return tm("This output was not made for the task: the filled sample or the own report.");
    case "sample_changed":
      return tm("The sample changed since the task ran. Run the task again.");
    case "template_unavailable":
      return tm(
        "The sample can no longer be filled: it changed or no longer passes the safety check. Run the task again.",
      );
    default:
      return null;
  }
}

const REASONS: Record<string, string> = {
  "not-found": "not found",
  invalid: "not a valid path",
  out_of_scope: "outside your rooms",
  hidden: "hidden or temporary file",
  result_folder: "in the result folder",
  excluded: "left out of search by its name",
  count: "too many files",
  size: "too large",
};
/** Why the box could not read a file of the pack (`reason_code`, O3). */
const UNREADABLE_CODES: Record<string, string> = {
  ocr_pending: "the text recognition (OCR) of this scan is still running; run the task again later",
  scanned: "scanned PDF without a text layer",
  image: "image without recognised text",
};

/** A refusal of the box in words, with the paths it names. */
export function officeErrorText(err: unknown, tm: Tm, drive = ""): string {
  const message = err instanceof Error ? err.message : String(err ?? "");
  if (/Missing VVS-Drive header/i.test(message)) return tm(NO_ROOM);
  // a frame socket that rejects the answer keeps only the code in the message
  if (!(err instanceof AdapterError) && /\bbox_shutting_down\b/.test(message)) {
    return tm(shutdownSourceText());
  }
  if (/unknown proposal_id/i.test(message)) {
    return tm("This proposal has expired or has already been started.");
  }
  if (err instanceof AdapterError) {
    let text = err.code ? codeText(err.code, err.status, tm) : null;
    if (!text && err.status === 404) {
      text = tm("A chosen folder or file, or the task, was not found, or you may not see it.");
    }
    if (!text && err.status === 403) text = tm("The box refused the request.");
    if (!text) text = message || tm("The box refused the request.");
    const items = (err.items ?? []).slice(0, 5).map((item) => {
      const reason = item.reason ? tm(REASONS[item.reason] ?? item.reason) : "";
      return reason ? `${relPath(item.path, drive)} (${reason})` : relPath(item.path, drive);
    });
    return items.length ? `${text} ${items.join("; ")}` : text;
  }
  return message || tm("The box did not answer.");
}

/** A failed job's error in words (the job keeps the code, not the HTTP status). */
function jobErrorText(view: OfficeTaskView, tm: Tm): string {
  const code = view.error ?? "";
  if (code === "schedule_skipped") {
    return scheduleOutcomeText(view.schedule, tm) ?? tm("The scheduled task did not complete.");
  }
  const text = codeText(code, code === "empty" ? 422 : undefined, tm);
  if (text) return text;
  return view.message || code || tm("The task produced no result.");
}

/** A path for people: relative to the active room when it is inside it. */
export function relPath(path: string, drive: string) {
  const root = drive.replace(/\/+$/, "");
  const clean = path.replace(/\/+$/, "");
  if (root && clean.startsWith(root + "/")) return clean.slice(root.length + 1);
  if (root && clean === root) return baseName(root);
  return clean.split("/").filter(Boolean).slice(-3).join("/");
}

function baseName(path: string) {
  return path.replace(/\/+$/, "").split("/").pop() ?? path;
}

/** Where a saved result is, for people: "<drive> › <folder> › <file>". The box
 *  names the drive (`drive`, `drive_name` of the save reply); without it the
 *  active drive stands in. Either a drive-absolute or a drive-relative path. */
export function savedWhere(
  path: string,
  save: { drive?: string | null; drive_name?: string | null } | undefined,
  activeDrive: string,
): string {
  const root = (save?.drive || activeDrive || "").replace(/\/+$/, "");
  const clean = path.replace(/\/+$/, "");
  const name = save?.drive_name || baseName(root);
  let rest: string[];
  if (root && clean.startsWith(root + "/")) {
    rest = clean.slice(root.length + 1).split("/");
  } else {
    rest = clean.split("/").filter(Boolean);
    if (rest[0] === "storage" && rest.length > 3) rest = rest.slice(3);
    else if (name && rest[0]?.toLowerCase() === name.toLowerCase()) rest = rest.slice(1);
  }
  return [name, ...rest.filter(Boolean)].filter(Boolean).join(" › ");
}

/* ---------- One shared poll per task ----------
   The chat card and the results panel show the same job; one poll serves
   both, and it stops once the job is no longer queued or running. */
type TaskEntry = {
  view: OfficeTaskView | null;
  error: unknown;
  drive: string;
  listeners: Set<() => void>;
  timer: number | null;
  inflight: boolean;
};
const taskEntries = new Map<string, TaskEntry>();

function isLive(view: OfficeTaskView | null) {
  return !view || view.status === "queued" || view.status === "running";
}

function scheduleTask(jobId: string) {
  const entry = taskEntries.get(jobId);
  if (!entry) return;
  if (entry.timer !== null) window.clearTimeout(entry.timer);
  entry.timer = null;
  if (!entry.listeners.size) return;
  const gone =
    entry.error instanceof AdapterError &&
    (entry.error.status === 404 || entry.error.status === 403);
  if (gone || !(isLive(entry.view) || entry.error)) return;
  entry.timer = window.setTimeout(() => void fetchTask(jobId), entry.error ? POLL_MS * 3 : POLL_MS);
}

async function fetchTask(jobId: string) {
  const entry = taskEntries.get(jobId);
  if (!entry || entry.inflight) return;
  entry.inflight = true;
  try {
    entry.view = await getOfficeTask(jobId, entry.drive || undefined);
    entry.error = null;
  } catch (err) {
    entry.error = err;
  } finally {
    entry.inflight = false;
  }
  entry.listeners.forEach((fn) => fn());
  scheduleTask(jobId);
}

export function useOfficeTask(jobId: string | null, drive: string) {
  const [, setTick] = useState(0);
  useEffect(() => {
    if (!jobId) return;
    let entry = taskEntries.get(jobId);
    if (!entry) {
      entry = {
        view: null,
        error: null,
        drive,
        listeners: new Set(),
        timer: null,
        inflight: false,
      };
      taskEntries.set(jobId, entry);
    }
    entry.drive = drive;
    const listener = () => setTick((n) => n + 1);
    entry.listeners.add(listener);
    void fetchTask(jobId);
    const held = entry;
    return () => {
      held.listeners.delete(listener);
      if (!held.listeners.size && held.timer !== null) {
        window.clearTimeout(held.timer);
        held.timer = null;
      }
    };
  }, [jobId, drive]);
  const entry = jobId ? taskEntries.get(jobId) : undefined;
  const refresh = useCallback(() => {
    if (jobId) void fetchTask(jobId);
  }, [jobId]);
  return { view: entry?.view ?? null, error: entry?.error ?? null, refresh };
}

/* ---------- Figures: grouped, never rounded ---------- */

const SEPARATORS: Record<string, [string, string]> = {
  en: [",", "."],
  hu: ["\u00a0", ","],
  da: [".", ","],
  de: [".", ","],
};
const YES_NO: Record<string, [string, string]> = {
  en: ["yes", "no"],
  hu: ["igen", "nem"],
  da: ["ja", "nej"],
  de: ["ja", "nein"],
};
const TRUE_WORDS = new Set(["1", "true", "yes", "y", "x"]);
const FALSE_WORDS = new Set(["0", "false", "no", "n", ""]);

function digits(negative: boolean, whole: string, fraction: string, lang: string) {
  const [thousands, point] = SEPARATORS[lang] ?? SEPARATORS.en;
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, thousands);
  return (negative ? "-" : "") + grouped + (fraction ? point + fraction : "");
}

/** A number with its own digits: only padded with zeros up to `minDecimals`. */
export function numberText(value: number, lang: string, minDecimals = 0) {
  const raw = String(value);
  const m = /^(-?)(\d+)(?:\.(\d+))?$/.exec(raw);
  if (!m) return raw;
  return digits(m[1] === "-", m[2], (m[3] ?? "").padEnd(minDecimals, "0"), lang);
}

/** Digits (whole + fraction) rounded half up to `decimals` places, as the DOCX does. */
function roundedDigits(
  negative: boolean,
  whole: string,
  fraction: string,
  decimals: number,
  lang: string,
) {
  if (fraction.length > decimals) {
    const up = fraction.charCodeAt(decimals) >= 53; // "5" and above
    let body = whole + fraction.slice(0, decimals);
    if (up) {
      const chars = body.split("");
      let i = chars.length - 1;
      while (i >= 0 && chars[i] === "9") chars[i--] = "0";
      if (i >= 0) chars[i] = String(Number(chars[i]) + 1);
      else chars.unshift("1");
      body = chars.join("");
    }
    whole = body.slice(0, body.length - decimals) || "0";
    fraction = body.slice(body.length - decimals);
  }
  whole = whole.replace(/^0+(?=\d)/, "");
  fraction = fraction.padEnd(decimals, "0");
  const zero = /^0*$/.test(whole + fraction);
  return digits(negative && !zero, whole, fraction, lang);
}

/** A number rounded half up to `decimals` places (number:N). */
export function fixedText(value: number, lang: string, decimals: number) {
  const m = /^(-?)(\d+)(?:\.(\d+))?$/.exec(String(value));
  if (!m) return String(value);
  return roundedDigits(m[1] === "-", m[2], m[3] ?? "", decimals, lang);
}

const percentSign = (lang: string) => (lang === "en" || lang === "hu" ? "%" : "\u00a0%");

/** A share as a percent: the decimal point moved two places in the digits, rounded half
 *  up to `decimals` places (percent:N). */
export function percentText(value: number, lang: string, decimals = 0) {
  const raw = String(value);
  const m = /^(-?)(\d+)(?:\.(\d+))?$/.exec(raw);
  if (!m) return raw;
  const fraction = (m[3] ?? "").padEnd(2, "0");
  return (
    roundedDigits(m[1] === "-", m[2] + fraction.slice(0, 2), fraction.slice(2), decimals, lang) +
    percentSign(lang)
  );
}

const AUTO_DECIMALS = 4;

function decimalsOf(value: number) {
  for (let d = 0; d < AUTO_DECIMALS; d++) {
    if (Math.abs(Number(value.toFixed(d)) - value) < 1e-9) return d;
  }
  return AUTO_DECIMALS;
}

/** How a percent column's numbers read, as task_report.percent_scale: fractions (0.08 for
 *  8%), percentage points (8 for 8%) or null when they mix both or no percentage reaches
 *  them; such a column shows its numbers as they are, without a % sign. */
function percentScale(values: number[]): "fraction" | "points" | null {
  const shares = values.filter((v) => v !== 0).map(Math.abs);
  if (!shares.length || Math.max(...shares) <= 1.5) return "fraction";
  if (Math.min(...shares) > 1.5 && Math.max(...shares) <= 1000) return "points";
  return null;
}

/** 40/5 (AC6): a column named a year whose values are whole years, as
 *  task_report._year_column: shown without thousands grouping ("2020", not "2 020"). */
const YEAR_HEADER = /(?:^|[\W_])(?:év|éve|ev|evszam|évszám|year|jahr|år|årstal)(?:$|[\W_])/i;

function yearColumn(name: string | undefined, values: number[]) {
  return (
    !!values.length &&
    YEAR_HEADER.test(name ?? "") &&
    values.every((v) => Number.isInteger(v) && v >= 1000 && v <= 2999)
  );
}

/** The display formats of a table's columns, as task_report.column_formats: an "auto"
 *  number column gets the decimals its values need (at most 4); a percent column holding
 *  percentage points (8 for 8%) is shown as it is (points:N), never multiplied again. */
export function columnFormats(
  formats: string[],
  rows: unknown[][],
  width: number,
  columns: string[] = [],
): string[] {
  return Array.from({ length: width }, (_, i) => {
    let fmt = formats[i] || "auto";
    const values = rows.map((row) => row[i]).filter(isNumber);
    const percent = /^percent:(\d)$/.exec(fmt);
    if (percent) {
      const scale = percentScale(values);
      if (scale === "points") return `points:${percent[1]}`;
      if (scale === null) fmt = "auto";
    }
    if ((fmt === "auto" || fmt === "number:0") && yearColumn(columns[i], values)) return "year";
    if (fmt === "auto" && values.length) {
      return `number:${Math.max(...values.map(decimalsOf))}`;
    }
    return fmt;
  });
}

function isNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

export function cellText(
  value: unknown,
  format: string,
  lang: string,
  codes: Record<string, string> = {},
): string {
  if (value === null || value === undefined) return "";
  // A step's "null" text in an empty cell is no value either (32/4, X47).
  if (typeof value === "string" && value.trim().toLowerCase() === "null") return "";
  if (format === "flag" || typeof value === "boolean") {
    const key = String(value).trim().toLowerCase();
    const [yes, no] = YES_NO[lang] ?? YES_NO.en;
    if (TRUE_WORDS.has(key)) return yes;
    if (FALSE_WORDS.has(key)) return no;
    return String(value);
  }
  if (format === "code") return codes[String(value)] ?? String(value);
  if (isNumber(value)) {
    const fixed = /^(number|percent|points):(\d)$/.exec(format);
    if (fixed?.[1] === "number") return fixedText(value, lang, Number(fixed[2]));
    if (fixed?.[1] === "percent") return percentText(value, lang, Number(fixed[2]));
    if (fixed?.[1] === "points") {
      return fixedText(value, lang, Number(fixed[2])) + percentSign(lang);
    }
    if (format === "auto") {
      return fixedText(value, lang, Math.min(decimalsOf(value), AUTO_DECIMALS));
    }
    return String(value);
  }
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

/* ---------- Small pieces ---------- */

const BUTTON =
  "inline-flex items-center gap-1.5 rounded-lg border border-ink/15 px-2.5 py-1 text-xs transition hover:bg-ink/10 disabled:cursor-default disabled:opacity-50";
const NOTE_AMBER =
  "rounded-lg border border-amber-300/40 bg-amber-400/10 px-3 py-2 text-[12px] text-amber-800 dark:text-amber-50";
const NOTE_ERROR =
  "rounded-lg border border-rose-400/40 bg-rose-500/10 px-3 py-2 text-[12px] text-rose-800 dark:text-rose-100";

function PrimaryButton({
  children,
  onClick,
  disabled,
}: {
  children: React.ReactNode;
  onClick: () => void;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition disabled:cursor-default disabled:opacity-50"
      style={{ backgroundColor: ACCENT, color: ON_ACCENT }}
    >
      {children}
    </button>
  );
}

function SecondaryButton({
  children,
  onClick,
  disabled,
}: {
  children: React.ReactNode;
  onClick: () => void;
  disabled?: boolean;
}) {
  return (
    <button type="button" onClick={onClick} disabled={disabled} className={BUTTON}>
      {children}
    </button>
  );
}

/* ---------- R-K3: a selection over the file limit of one run ---------- */

type RunMode = "batches" | "first";

/** The coverage a refused start carries (413 too_many_files and its kin). */
export function refusedCoverage(err: unknown): OfficeCoverage | null {
  return err instanceof AdapterError && err.coverage ? err.coverage : null;
}

function extensionOf(path: string) {
  const name = path.slice(path.lastIndexOf("/") + 1);
  const dot = name.lastIndexOf(".");
  return dot > 0 ? name.slice(dot).toLowerCase() : "";
}

function typeLabel(ext: string) {
  return ext.replace(/^\./, "").toUpperCase() || "?";
}

function batchesFor(coverage: OfficeCoverage, count: number) {
  return Math.ceil(count / Math.max(1, coverage.maxFiles));
}

/** The run a selection of `count` files gets: the user's choice while it is
 *  possible, else batches when the request allows them, else the first files. */
function effectiveRun(coverage: OfficeCoverage, count: number, chosen: RunMode | null): RunMode {
  const batchesFit = coverage.batchable && batchesFor(coverage, count) <= coverage.maxBatches;
  if (chosen === "first" || (chosen === "batches" && batchesFit)) return chosen;
  return batchesFit ? "batches" : "first";
}

/** What one run reads of a selection over the limit, said before the start, and
 *  the choice: batches (a count, a total or a list), the first files, a file type
 *  or, in a proposal, a subfolder. Nothing is cut without the user seeing it. */
function LimitChoice({
  coverage,
  count,
  run,
  onRun,
  types,
  onTypes,
  subfolders = [],
  onSubfolder,
  drive,
  disabled,
}: {
  coverage: OfficeCoverage;
  count: number;
  run: RunMode;
  onRun: (run: RunMode) => void;
  types: string[];
  onTypes: (types: string[]) => void;
  subfolders?: { folder: string; files: number }[];
  onSubfolder?: (folder: string) => void;
  drive: string;
  disabled?: boolean;
}) {
  const { tm } = useLang();
  const group = useId();
  const batches = batchesFor(coverage, count);
  const fits = batches <= coverage.maxBatches;
  const chip = (active: boolean) =>
    `rounded-full border px-2 py-0.5 text-[11px] transition disabled:opacity-50 ${
      active ? "border-amber-600/60 bg-amber-500/20 font-medium" : "border-ink/15 hover:bg-ink/10"
    }`;
  return (
    <div className={`${NOTE_AMBER} space-y-1.5`}>
      <div className="font-semibold">
        {tm("This selection has {n} files; one run of a task reads at most {max}.")
          .replace("{n}", String(count))
          .replace("{max}", String(coverage.maxFiles))}
      </div>
      {!coverage.batchable && (
        <div>
          {tm("This request is a free-text analysis: its results cannot be combined over batches.")}
        </div>
      )}
      <div className="space-y-1">
        {coverage.batchable && (
          <label className="flex items-start gap-2">
            <input
              type="radio"
              name={group}
              className="mt-0.5"
              checked={run === "batches"}
              disabled={disabled || !fits}
              onChange={() => onRun("batches")}
            />
            <span>
              {fits
                ? tm(
                    "Run it in {n} batches: the counts, totals and lists of the batches are combined.",
                  ).replace("{n}", String(batches))
                : tm("Too many files even in batches (at most {n} batches of {max} files).")
                    .replace("{n}", String(coverage.maxBatches))
                    .replace("{max}", String(coverage.maxFiles))}
            </span>
          </label>
        )}
        <label className="flex items-start gap-2">
          <input
            type="radio"
            name={group}
            className="mt-0.5"
            checked={run === "first"}
            disabled={disabled}
            onChange={() => onRun("first")}
          />
          <span>
            {tm("Read only the first {max} files (in folder order); the rest is left out.").replace(
              "{max}",
              String(coverage.maxFiles),
            )}
          </span>
        </label>
      </div>
      {(coverage.types.length > 1 || subfolders.length > 1) && (
        <div className="space-y-1">
          <div className="text-[11px]">{tm("Or narrow the selection:")}</div>
          <div className="flex flex-wrap gap-1.5">
            {coverage.types.length > 1 &&
              coverage.types.map((t) => (
                <button
                  key={t.ext}
                  type="button"
                  disabled={disabled}
                  className={chip(types.includes(t.ext))}
                  onClick={() =>
                    onTypes(
                      types.includes(t.ext) ? types.filter((x) => x !== t.ext) : [...types, t.ext],
                    )
                  }
                >
                  {tm("only {type} ({n})")
                    .replace("{type}", typeLabel(t.ext))
                    .replace("{n}", String(t.files))}
                </button>
              ))}
            {onSubfolder &&
              subfolders.length > 1 &&
              subfolders.map((s) => (
                <button
                  key={s.folder}
                  type="button"
                  disabled={disabled}
                  className={chip(false)}
                  title={s.folder}
                  onClick={() => onSubfolder(s.folder)}
                >
                  {tm("only {folder} ({n})")
                    .replace("{folder}", relPath(s.folder, drive) || baseName(s.folder))
                    .replace("{n}", String(s.files))}
                </button>
              ))}
          </div>
        </div>
      )}
    </div>
  );
}

/** A work pack the box refused as too large (R-K3): the same choice, then a new start. */
export function PackLimitPanel({
  coverage,
  drive,
  busy,
  onRun,
  onClose,
}: {
  coverage: OfficeCoverage;
  drive: string;
  busy?: boolean;
  onRun: (choice: OfficeRunChoice) => void;
  onClose: () => void;
}) {
  const { tm } = useLang();
  const [types, setTypes] = useState<string[]>([]);
  const [chosen, setChosen] = useState<RunMode | null>(null);
  const count = types.length
    ? coverage.types.filter((t) => types.includes(t.ext)).reduce((n, t) => n + t.files, 0)
    : coverage.files;
  const over = count > coverage.maxFiles;
  const run = effectiveRun(coverage, count, chosen);
  return (
    <div className="mb-2 space-y-2 rounded-xl border border-ink/10 bg-ink/[0.04] p-3">
      {over ? (
        <LimitChoice
          coverage={coverage}
          count={count}
          run={run}
          onRun={setChosen}
          types={types}
          onTypes={setTypes}
          drive={drive}
          disabled={busy}
        />
      ) : (
        <div className="space-y-1.5">
          <div className={NOTE_AMBER}>
            {tm("{n} files: one run of a task reads them all.").replace("{n}", String(count))}
          </div>
          {coverage.types.length > 1 && (
            <button type="button" className={BUTTON} onClick={() => setTypes([])} disabled={busy}>
              {tm("Every file type")}
            </button>
          )}
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        <PrimaryButton
          onClick={() =>
            onRun({ run: over ? run : undefined, types: types.length ? types : undefined })
          }
          disabled={busy || count === 0}
        >
          {busy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
          {tm("Start the task")}
        </PrimaryButton>
        <button type="button" onClick={onClose} disabled={busy} className={BUTTON}>
          {tm("Dismiss")}
        </button>
      </div>
    </div>
  );
}

function stepIcon(status: string | undefined) {
  if (status === "done")
    return <Check className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-300" />;
  if (status === "failed")
    return <XCircle className="h-3.5 w-3.5 text-rose-600 dark:text-rose-300" />;
  if (status === "skipped") return <MinusCircle className="h-3.5 w-3.5 text-ink/40" />;
  return <CircleDashed className="h-3.5 w-3.5 text-ink/35" />;
}

const PHASES: Record<string, string> = {
  start: "Starting the task",
  pack: "Reading the files",
  extract: "Reading the figures from the documents",
  select: "Choosing the methods",
  bind: "Matching a method to the files",
  plan: "Planning the steps",
  sql: "Computing a step",
  check: "Checking the result",
  fix: "Correcting a step",
  report: "Writing the report",
};

/** The running phase of an office task in words (the job list's line). */
export function officePhaseText(phase: string | null | undefined, tm: Tm): string | null {
  const text = phase ? PHASES[phase] : undefined;
  return text ? `${tm(text)}…` : null;
}

/** A finished task's outcome in one or two words, where it is not a plain
 *  "Completed" (the job list, the panel header). */
export function officeOutcomeText(
  taskStatus: string | null | undefined,
  tm: Tm,
  answered = false,
): string | null {
  // R-M13: an answered question is closed; the task goes on in a new run.
  if (taskStatus === "question" && answered) return tm("Answered");
  switch (taskStatus) {
    case "partial":
      return tm("Partly ready");
    case "question":
      return tm("Has a question");
    case "empty":
    case "failed":
      return tm("No result");
    default:
      return null;
  }
}

/** An interrupted job's state: the box's or the app's restart, or a shutdown, when the
 *  adapter says so (the job's `error`), else the plain "Interrupted". */
export function interruptedText(error: string | null | undefined, tm: Tm): string {
  if (error === "box_restart" || error === "adapter_restart")
    return tm("Interrupted by a restart");
  if (error === "box_shutdown") return tm("Interrupted by a shutdown");
  return tm("Interrupted");
}

/** R-M13: a refinement is named after the task it refines. */
export function refinementTitle(title: string, tm: Tm): string {
  return tm("{title} – refinement").replace("{title}", title);
}

/** A job's line in the list: a refinement under its task's title, else its request. */
export function officeJobLabel(
  job: { query?: string | null; title?: string | null; refines?: string | null },
  tm: Tm,
): string {
  if (job.refines && job.title) return refinementTitle(job.title, tm);
  return job.query ?? "";
}

/** R-A1: the box's estimate of the time left, as a band; no number when the
 *  box had too little to go on, and then it says when there will be one. */
export function estimateText(
  estimate: AdapterTaskEstimate | null | undefined,
  tm: Tm,
): string | null {
  if (!estimate) return null;
  if (!estimate.known) {
    if (estimate.reason === "finishing") return tm("Checking the result: no time estimate");
    if (estimate.reason === "longer_than_usual")
      return tm("Taking longer than usual: no time estimate");
    return estimate.reason === "after_second_step"
      ? tm("Estimate after the second step")
      : tm("Estimate after the first finished tasks");
  }
  if (estimate.high <= 60) return tm("Estimated time left: under 1 min");
  const low = Math.max(1, Math.round(estimate.low / 60));
  const high = Math.max(low, Math.ceil(estimate.high / 60));
  return low === high
    ? tm("Estimated time left: about {n} min").replace("{n}", String(low))
    : tm("Estimated time left: about {a}–{b} min")
        .replace("{a}", String(low))
        .replace("{b}", String(high));
}

/** One line of where a task stands. */
function taskStatusText(view: OfficeTaskView, tm: Tm): string {
  if (view.cancelRequested && isLive(view)) return tm("Stopping…");
  if (view.status === "queued") {
    return view.queuePosition
      ? tm("Waiting in the queue (position {n}).").replace("{n}", String(view.queuePosition))
      : tm("Waiting in the queue.");
  }
  if (view.status === "running") {
    const phase = view.progressPhase ? PHASES[view.progressPhase] : undefined;
    const batch =
      view.batches > 1 && view.batch
        ? `${tm("Batch {k} of {n}.")
            .replace("{k}", String(view.batch))
            .replace("{n}", String(view.batches))} `
        : "";
    const steps = view.progressTotal
      ? ` ${tm("Step {done} of {total}.")
          .replace("{done}", String(view.progressDone))
          .replace("{total}", String(view.progressTotal))}`
      : "";
    return `${batch}${tm(phase ?? "Working on the task")}…${steps}`;
  }
  if (view.status === "cancelled") return tm("The task was stopped.");
  if (view.status === "interrupted") return interruptedText(view.error, tm);
  if (view.status !== "done") return jobErrorText(view, tm);
  if (view.answeredBy) return tm("Answered: the task continues as a new run.");
  switch (view.taskStatus) {
    case "done":
      return view.approved?.schedule_id
        ? tm("Ready: the schedule saved it without human approval.")
        : tm("Ready: check the result, then approve it.");
    case "partial":
      return tm("Partly ready: some figures were not computed or a control failed.");
    case "question":
      return tm("The task has a question for you.");
    default:
      return tm("The task produced no result.");
  }
}

function useStop(jobId: string, drive: string, refresh: () => void) {
  const { tm } = useLang();
  const [stopping, setStopping] = useState(false);
  const stop = useCallback(async () => {
    setStopping(true);
    try {
      await cancelRagJob(jobId, drive || undefined);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : tm("The job could not be cancelled."));
      setStopping(false);
      return;
    }
    refresh();
  }, [jobId, drive, refresh, tm]);
  return { stopping, stop };
}

/* ---------- Work pack: folders and files of the caller's scope ---------- */

type Entry = { path: string; name: string; file: boolean };

/** Browse the rooms the box lists and tick folders or files. A ticked folder
 *  takes everything under it, as the box's work pack does. */
export function WorkPackPicker({
  drive,
  value,
  onChange,
}: {
  drive: string;
  value: WorkPack;
  onChange: (value: WorkPack) => void;
}) {
  const { tm } = useLang();
  // R-K5 3/2: every room the box grants, not only the search scope's; the
  // task asks for the drives of its files and the box decides.
  const [rooms, setRooms] = useState<ScopeDrive[]>([]);
  const [room, setRoom] = useState("");
  const [current, setCurrent] = useState("");
  const [entries, setEntries] = useState<Entry[] | null>(null);
  const [failed, setFailed] = useState(false);
  const request = useRef(0);

  const browse = useCallback(async (roomPath: string, path: string) => {
    const id = ++request.current;
    setCurrent(path);
    setEntries(null);
    setFailed(false);
    const res = await listDriveChildren({ data: { drive: `${roomPath}/`, path } });
    if (id !== request.current) return;
    if (!res.ok) setFailed(true);
    setEntries(
      res.entries
        .filter((e) => !e.name.startsWith("~") && !e.name.startsWith("."))
        .map((e) => ({ path: e.path, name: e.name, file: e.file }))
        .sort((a, b) => Number(a.file) - Number(b.file) || a.name.localeCompare(b.name)),
    );
  }, []);

  useEffect(() => {
    let cancelled = false;
    void listScope(drive).then((scope) => {
      if (cancelled) return;
      setRooms(scope.drives);
      const active = drive.replace(/\/+$/, "");
      const first = scope.drives.find((r) => r.path === active) ?? scope.drives[0];
      if (first) {
        setRoom(first.path);
        void browse(first.path, first.path);
      } else {
        setEntries([]);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [drive, browse]);

  const count = packSize(value);
  const inChosenFolder = (path: string) =>
    value.folders.some((folder) => path !== folder && path.startsWith(folder + "/"));
  const isChosen = (path: string) => value.folders.includes(path) || value.files.includes(path);

  function toggle(path: string, file: boolean) {
    if (isChosen(path)) {
      onChange({
        folders: value.folders.filter((p) => p !== path),
        files: value.files.filter((p) => p !== path),
      });
      return;
    }
    if (count >= MAX_ITEMS) return;
    if (file) {
      onChange({ ...value, files: [...value.files, path] });
      return;
    }
    // A folder replaces whatever was chosen inside it.
    const inside = (p: string) => p.startsWith(path + "/");
    onChange({
      folders: [...value.folders.filter((p) => !inside(p)), path],
      files: value.files.filter((p) => !inside(p)),
    });
  }

  const crumbs = current
    ? current
        .slice(room.length)
        .split("/")
        .filter(Boolean)
        .map((name, i, all) => ({ name, path: `${room}/${all.slice(0, i + 1).join("/")}` }))
    : [];
  const roomName = rooms.find((r) => r.path === room)?.name ?? baseName(room);
  const currentCovered = current ? inChosenFolder(current) : false;

  if (rooms.length === 0 && entries !== null) {
    return <div className={NOTE_AMBER}>{tm(NO_ROOM)}</div>;
  }

  return (
    <div className="rounded-lg border border-ink/10 bg-shade/20 p-2">
      {rooms.length > 1 && (
        <select
          value={room}
          onChange={(e) => {
            setRoom(e.target.value);
            void browse(e.target.value, e.target.value);
          }}
          className="mb-2 w-full rounded-lg border border-ink/15 bg-shade/30 px-2 py-1 text-xs text-ink outline-none"
          aria-label={tm("Room")}
        >
          {rooms.map((r) => (
            <option key={r.path} value={r.path} className="bg-surface-2">
              {r.name}
            </option>
          ))}
        </select>
      )}
      <div className="mb-1 flex flex-wrap items-center gap-1 text-[11px]">
        <button
          type="button"
          onClick={() => void browse(room, room)}
          className="hover:underline"
          style={{ color: ACCENT_TEXT }}
        >
          {roomName}
        </button>
        {crumbs.map((c) => (
          <span key={c.path} className="inline-flex items-center gap-1">
            <ChevronRight className="h-3 w-3 text-ink/40" />
            <button
              type="button"
              onClick={() => void browse(room, c.path)}
              className="hover:underline"
              style={{ color: ACCENT_TEXT }}
            >
              {c.name}
            </button>
          </span>
        ))}
      </div>
      {current && (
        <label className="mb-1 flex items-center gap-2 rounded px-1.5 py-1 text-xs hover:bg-ink/5">
          <input
            type="checkbox"
            checked={isChosen(current) || currentCovered}
            disabled={currentCovered || (!isChosen(current) && count >= MAX_ITEMS)}
            onChange={() => toggle(current, false)}
          />
          <span className="font-medium">{tm("This whole folder")}</span>
        </label>
      )}
      <div className="max-h-52 space-y-0.5 overflow-y-auto pr-1">
        {entries === null && <Loader2 className="h-3.5 w-3.5 animate-spin text-ink/50" />}
        {failed && (
          <div className="text-[11px] text-amber-700 dark:text-amber-300">
            {tm("The folder could not be listed.")}
          </div>
        )}
        {entries?.length === 0 && !failed && (
          <div className="text-[11px] text-ink/50">{tm("This folder is empty.")}</div>
        )}
        {entries?.map((e) => {
          const covered = inChosenFolder(e.path) || isChosen(current);
          const chosen = isChosen(e.path);
          return (
            <div
              key={e.path}
              className="flex items-center gap-2 rounded px-1.5 py-0.5 hover:bg-ink/5"
            >
              <input
                type="checkbox"
                checked={chosen || covered}
                disabled={covered || (!chosen && count >= MAX_ITEMS)}
                onChange={() => toggle(e.path, e.file)}
                aria-label={e.name}
              />
              {e.file ? (
                <span className="flex min-w-0 flex-1 items-center gap-1.5 py-0.5 text-xs">
                  <FileText className="h-3.5 w-3.5 shrink-0 text-ink/45" />
                  <span className="truncate">{e.name}</span>
                </span>
              ) : (
                <button
                  type="button"
                  onClick={() => void browse(room, e.path)}
                  className="flex min-w-0 flex-1 items-center gap-1.5 py-0.5 text-left text-xs"
                >
                  <FolderOpen className="h-3.5 w-3.5 shrink-0" style={{ color: ACCENT_TEXT }} />
                  <span className="truncate">{e.name}</span>
                  <ChevronRight className="ml-auto h-3 w-3 shrink-0 text-ink/35" />
                </button>
              )}
            </div>
          );
        })}
      </div>
      {count >= MAX_ITEMS && (
        <div className="mt-1 text-[11px] text-amber-700 dark:text-amber-300">
          {tm("At most {n} folders and files can be chosen.").replace("{n}", String(MAX_ITEMS))}
        </div>
      )}
    </div>
  );
}

/** Name = value rows the task should use; they win over the planner's. */
export function ParamsEditor({
  rows,
  onChange,
  disabled,
}: {
  rows: ParamRow[];
  onChange: (rows: ParamRow[]) => void;
  disabled?: boolean;
}) {
  const { tm } = useLang();
  const input =
    "min-w-0 rounded-md border border-ink/15 bg-shade/30 px-2 py-1 text-xs text-ink outline-none focus:border-ink/30 disabled:opacity-60";
  return (
    <div className="space-y-1.5">
      <datalist id="office-param-names">
        {KNOWN_PARAMS.map((name) => (
          <option key={name} value={name} />
        ))}
      </datalist>
      {rows.map((row, index) => (
        <div key={index} className="flex items-center gap-1.5">
          <input
            value={row.name}
            onChange={(e) =>
              onChange(rows.map((r, i) => (i === index ? { ...r, name: e.target.value } : r)))
            }
            maxLength={MAX_PARAM_NAME}
            list="office-param-names"
            placeholder={tm("Name")}
            aria-label={tm("Parameter name")}
            disabled={disabled}
            className={`${input} w-36`}
          />
          <span className="text-ink/40">=</span>
          <input
            value={row.value}
            onChange={(e) =>
              onChange(rows.map((r, i) => (i === index ? { ...r, value: e.target.value } : r)))
            }
            maxLength={MAX_PARAM_VALUE}
            placeholder={tm("Value")}
            aria-label={tm("Parameter value")}
            disabled={disabled}
            className={`${input} flex-1`}
          />
          <button
            type="button"
            onClick={() => onChange(rows.filter((_, i) => i !== index))}
            disabled={disabled}
            className="grid h-6 w-6 shrink-0 place-items-center rounded-md text-ink/45 hover:bg-ink/10 hover:text-ink disabled:opacity-50"
            title={tm("Remove")}
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      ))}
      <button
        type="button"
        onClick={() => onChange([...rows, { name: "", value: "" }])}
        disabled={disabled || rows.length >= MAX_PARAMS}
        className={BUTTON}
      >
        <Plus className="h-3.5 w-3.5" />
        {tm("Add parameter")}
      </button>
    </div>
  );
}

/** The composer's work pack: the files a task reads in full, and its parameters. */
export function WorkPackComposer({
  drive,
  pack,
  params,
  onPack,
  onParams,
  onClose,
  fromChat = false,
  onBackToChat,
  sample,
  onSample,
  withReport,
  onWithReport,
}: {
  drive: string;
  pack: WorkPack;
  params: ParamRow[];
  onPack: (pack: WorkPack) => void;
  onParams: (rows: ParamRow[]) => void;
  /** Clears the selection and closes the panel. */
  onClose: () => void;
  /** The chosen files turned the chat into a task (E64): say so, offer the way back. */
  fromChat?: boolean;
  onBackToChat?: () => void;
  /** E32 S8b: the sample role (one chosen file or a library template; the rest is data). */
  sample: SampleChoice | null;
  onSample: (choice: SampleChoice | null) => void;
  withReport: boolean;
  onWithReport: (value: boolean) => void;
}) {
  const { tm } = useLang();
  const office = useOffice();
  const [browsing, setBrowsing] = useState(packSize(pack) === 0);
  const [showParams, setShowParams] = useState(params.length > 0);
  const [declined, setDeclined] = useState<string | null>(null);
  const chosen = [
    ...pack.folders.map((path) => ({ path, file: false })),
    ...pack.files.map((path) => ({ path, file: true })),
  ];
  const samplePath = sample?.kind === "path" ? sample.path : null;
  // A sample that left the chosen files is no sample any more.
  useEffect(() => {
    if (samplePath && !pack.files.includes(samplePath)) onSample(null);
  }, [samplePath, pack.files, onSample]);
  const guess = !sample ? predictSample(pack.files) : null;
  const dataMissing =
    samplePath !== null &&
    pack.folders.length === 0 &&
    pack.files.every((path) => path === samplePath);
  return (
    <div className="mb-2 space-y-2 rounded-xl border border-ink/10 bg-ink/[0.04] p-2.5">
      <div className="flex items-center gap-2">
        <Briefcase className="h-4 w-4 shrink-0" style={{ color: ACCENT_TEXT }} />
        <div className="min-w-0 flex-1">
          <div className="text-[12px] font-semibold text-ink">{tm("Task on files")}</div>
          <div className="text-[11px] text-ink/55">
            {tm(
              "The task reads every chosen file in full and computes its result from them. Write what it should do, then send.",
            )}
          </div>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="grid h-7 w-7 shrink-0 place-items-center rounded-md text-ink/45 hover:bg-ink/10 hover:text-ink"
          title={tm("Clear the selection")}
          aria-label={tm("Clear the selection")}
        >
          <X className="h-4 w-4" />
        </button>
      </div>
      {fromChat && packSize(pack) > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-ink/10 bg-shade/20 px-2 py-1.5 text-[11.5px] text-ink/70">
          <Briefcase className="h-3.5 w-3.5 shrink-0" style={{ color: ACCENT_TEXT }} />
          <span className="min-w-0 flex-1">
            {tm("Files are chosen, so the switch is on Task: your message runs as a task on them.")}
          </span>
          {onBackToChat && (
            <button type="button" onClick={onBackToChat} className={BUTTON}>
              <MessageSquare className="h-3.5 w-3.5" />
              {tm("Back to chat")}
            </button>
          )}
        </div>
      )}
      {chosen.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {chosen.map((item) => (
            <span
              key={item.path}
              className="inline-flex max-w-full items-center gap-1 rounded-full border border-ink/15 px-2 py-0.5 text-[11px]"
              style={samplePath === item.path ? { borderColor: ACCENT_TEXT } : undefined}
              title={item.path}
            >
              {item.file ? (
                <FileText className="h-3 w-3 shrink-0 text-ink/50" />
              ) : (
                <Folder className="h-3 w-3 shrink-0" style={{ color: ACCENT_TEXT }} />
              )}
              <span className="truncate">{relPath(item.path, drive)}</span>
              <DriveTag path={item.path} />
              {item.file && canBeSample(item.path) && (
                <SampleToggle
                  active={samplePath === item.path}
                  onClick={() =>
                    onSample(samplePath === item.path ? null : { kind: "path", path: item.path })
                  }
                />
              )}
              <button
                type="button"
                onClick={() =>
                  onPack({
                    folders: pack.folders.filter((p) => p !== item.path),
                    files: pack.files.filter((p) => p !== item.path),
                  })
                }
                className="text-ink/45 hover:text-ink"
                title={tm("Remove")}
              >
                <X className="h-3 w-3" />
              </button>
            </span>
          ))}
        </div>
      )}
      <SampleOptions
        drive={drive}
        drives={office.drives}
        sample={sample}
        onSample={onSample}
        withReport={withReport}
        onWithReport={onWithReport}
        suggestion={guess && guess.path !== declined ? guess : null}
        onDismissSuggestion={() => setDeclined(guess?.path ?? null)}
        dataMissing={dataMissing}
      />
      <div className="flex flex-wrap gap-2">
        <button type="button" onClick={() => setBrowsing((v) => !v)} className={BUTTON}>
          <FolderOpen className="h-3.5 w-3.5" />
          {browsing ? tm("Hide the file list") : tm("Choose folders and files")}
        </button>
        <button type="button" onClick={() => setShowParams((v) => !v)} className={BUTTON}>
          {tm("Parameters")}
          {params.length > 0 && <span className="text-ink/50">· {params.length}</span>}
        </button>
      </div>
      {browsing && <WorkPackPicker drive={drive} value={pack} onChange={onPack} />}
      {showParams && (
        <div className="space-y-1">
          <div className="text-[11px] text-ink/55">
            {tm("Values the task should use, for example reference_date = 2026-06-30.")}
          </div>
          <ParamsEditor rows={params} onChange={onParams} />
        </div>
      )}
    </div>
  );
}

/* ---------- The task in the chat: a compact progress card ---------- */

export function OfficeTaskCard({ jobId }: { jobId: string }) {
  const { tm } = useLang();
  const ctx = useOffice();
  const [current, setCurrent] = useState(jobId);
  const { view, error, refresh } = useOfficeTask(current, ctx.drive);
  const { stopping, stop } = useStop(current, ctx.drive, refresh);

  // An answered question continues in a new job: the card follows it.
  useEffect(() => {
    if (view?.answeredBy && view.answeredBy !== current) setCurrent(view.answeredBy);
  }, [view?.answeredBy, current]);

  const live = isLive(view);
  const ready = view?.status === "done" && Boolean(view.draft);
  return (
    <div className="w-full max-w-[640px] rounded-xl border border-ink/10 bg-ink/[0.04] p-3">
      <div className="flex items-start gap-2">
        <Briefcase className="mt-0.5 h-4 w-4 shrink-0" style={{ color: ACCENT_TEXT }} />
        <div className="min-w-0 flex-1">
          <div className="text-[12px] font-semibold text-ink">{tm("Task on files")}</div>
          {view?.query && <div className="line-clamp-2 text-[12px] text-ink/75">{view.query}</div>}
          <div className="mt-1 flex items-center gap-1.5 text-[11.5px] text-ink/60">
            {live && <Loader2 className="h-3.5 w-3.5 animate-spin text-brand-soft" />}
            {view?.status === "done" && view.taskStatus === "question" && (
              <AlertTriangle className="h-3.5 w-3.5 text-amber-700 dark:text-amber-300" />
            )}
            <span>
              {view
                ? taskStatusText(view, tm)
                : error
                  ? officeErrorText(error, tm, ctx.drive)
                  : tm("Loading…")}
            </span>
          </div>
        </div>
      </div>
      <div className="mt-2 flex flex-wrap gap-2">
        <button type="button" onClick={() => ctx.openTask(current)} className={BUTTON}>
          {view?.taskStatus === "question" && !live
            ? tm("Answer the question")
            : ready
              ? tm("Open the result")
              : tm("Show the steps")}
          <ChevronRight className="h-3.5 w-3.5" />
        </button>
        {live && view && !view.cancelRequested && (
          <button type="button" onClick={() => void stop()} disabled={stopping} className={BUTTON}>
            <Square className="h-3 w-3" />
            {tm("Stop")}
          </button>
        )}
      </div>
    </div>
  );
}

/* ---------- The task in the results column: steps, questions, draft ---------- */

function QuestionForm({
  questions,
  drive,
  disabled,
  onSend,
}: {
  questions: OfficeTaskQuestion[];
  drive: string;
  disabled: boolean;
  onSend: (answers: Record<string, string>, pack: WorkPack) => void;
}) {
  const { tm } = useLang();
  // R-M13: the answer may name the files the question is about (the box
  // checks every path against the caller's drives).
  const [pack, setPack] = useState<WorkPack>(EMPTY_PACK);
  const [browsing, setBrowsing] = useState(false);
  const [answers, setAnswers] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      questions.map((q) => [
        q.name,
        q.default === null || q.default === undefined ? "" : String(q.default),
      ]),
    ),
  );
  const filled = Object.fromEntries(
    Object.entries(answers)
      .map(([name, value]) => [name, value.trim()])
      .filter(([, value]) => value),
  );
  const chosen = [
    ...pack.folders.map((path) => ({ path, file: false })),
    ...pack.files.map((path) => ({ path, file: true })),
  ];
  return (
    <div className="space-y-3 rounded-xl border border-amber-300/40 bg-amber-400/10 p-3">
      <div className="text-[12px] font-semibold text-amber-900 dark:text-amber-50">
        {tm("The task needs your answer before it computes anything.")}
      </div>
      {questions.map((q) => (
        <div key={q.name} className="space-y-1.5">
          <div className="text-[12.5px] text-ink">{q.question || q.name}</div>
          {q.why && <div className="text-[11px] text-ink/55">{q.why}</div>}
          {q.options.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {q.options.map((option) => (
                <button
                  key={option}
                  type="button"
                  onClick={() => setAnswers((a) => ({ ...a, [q.name]: option }))}
                  disabled={disabled}
                  className={`rounded-full border px-2.5 py-0.5 text-[11.5px] transition ${
                    answers[q.name] === option
                      ? "border-transparent"
                      : "border-ink/15 hover:bg-ink/10"
                  }`}
                  style={
                    answers[q.name] === option
                      ? { backgroundColor: ACCENT, color: ON_ACCENT }
                      : undefined
                  }
                >
                  {option}
                </button>
              ))}
            </div>
          )}
          <input
            value={answers[q.name] ?? ""}
            onChange={(e) => setAnswers((a) => ({ ...a, [q.name]: e.target.value }))}
            disabled={disabled}
            placeholder={q.options.length ? tm("Or write another answer") : tm("Your answer")}
            maxLength={MAX_PARAM_VALUE}
            className="w-full rounded-md border border-ink/15 bg-shade/30 px-2 py-1 text-xs text-ink outline-none focus:border-ink/30"
          />
        </div>
      ))}
      <div className="space-y-1.5">
        <div className="text-[11px] text-ink/55">
          {tm(
            "Does the answer refer to a file the task did not read? Add it here: it joins the task's files.",
          )}
        </div>
        {chosen.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {chosen.map((item) => (
              <span
                key={item.path}
                className="inline-flex max-w-full items-center gap-1 rounded-full border border-ink/15 px-2 py-0.5 text-[11px]"
                title={item.path}
              >
                {item.file ? (
                  <FileText className="h-3 w-3 shrink-0 text-ink/50" />
                ) : (
                  <Folder className="h-3 w-3 shrink-0" style={{ color: ACCENT_TEXT }} />
                )}
                <span className="truncate">{relPath(item.path, drive)}</span>
                <DriveTag path={item.path} />
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() =>
                    setPack({
                      folders: pack.folders.filter((p) => p !== item.path),
                      files: pack.files.filter((p) => p !== item.path),
                    })
                  }
                  className="text-ink/45 hover:text-ink"
                  title={tm("Remove")}
                >
                  <X className="h-3 w-3" />
                </button>
              </span>
            ))}
          </div>
        )}
        <button
          type="button"
          onClick={() => setBrowsing((v) => !v)}
          disabled={disabled}
          className={BUTTON}
        >
          <FolderOpen className="h-3.5 w-3.5" />
          {browsing ? tm("Hide the file list") : tm("Add folders or files")}
        </button>
        {browsing && <WorkPackPicker drive={drive} value={pack} onChange={setPack} />}
      </div>
      <PrimaryButton
        onClick={() => onSend(filled, pack)}
        disabled={disabled || (Object.keys(filled).length === 0 && packSize(pack) === 0)}
      >
        {disabled && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
        {tm("Send the answers")}
      </PrimaryButton>
    </div>
  );
}

/** R-M9: a finished task's result refined with a new message, in the task's own
 *  view. E32: the sample may change with it (another one, none) and so may the
 *  own report next to it; what is not touched stays as the task had it. */
function RefineForm({
  disabled,
  view,
  onSend,
}: {
  disabled: boolean;
  view: OfficeTaskView;
  onSend: (
    text: string,
    change: { sample?: TaskSample | null; withReport?: boolean },
  ) => Promise<boolean>;
}) {
  const { tm } = useLang();
  const ctx = useOffice();
  const [text, setText] = useState("");
  const initial: SampleChoice | null = view.sample
    ? "path" in view.sample
      ? { kind: "path", path: view.sample.path }
      : {
          kind: "library",
          id: view.sample.library,
          name: view.template?.sample?.name || view.sample.library,
        }
    : null;
  const [sample, setSample] = useState<SampleChoice | null>(initial);
  const [withReport, setWithReport] = useState(view.withReport);
  const value = text.trim();
  async function send() {
    if (!value || disabled) return;
    const change: { sample?: TaskSample | null; withReport?: boolean } = {};
    if (!sameSample(sample, initial)) change.sample = sampleParam(sample) ?? null;
    if (sample && withReport !== view.withReport) change.withReport = withReport;
    if (await onSend(value, change)) setText("");
  }
  return (
    <div className="space-y-2 rounded-xl border border-ink/10 bg-ink/[0.04] p-3">
      <div className="text-[12px] font-semibold text-ink">{tm("Refine the result")}</div>
      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
            e.preventDefault();
            void send();
          }
        }}
        disabled={disabled}
        rows={3}
        maxLength={MAX_QUERY}
        placeholder={tm(
          "What should change or be added? The task runs again on the same files, with the original request, the conversation and this result.",
        )}
        className="w-full resize-y rounded-md border border-ink/15 bg-shade/30 px-2 py-1.5 text-xs text-ink outline-none focus:border-ink/30"
      />
      {(initial || ctx.enabled) && (
        <SampleOptions
          drive={ctx.drive}
          drives={ctx.drives}
          sample={sample}
          onSample={setSample}
          withReport={withReport}
          onWithReport={setWithReport}
          disabled={disabled}
          compact
        />
      )}
      <PrimaryButton onClick={() => void send()} disabled={disabled || !value}>
        {disabled && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
        {tm("Refine")}
      </PrimaryButton>
    </div>
  );
}

async function blobDownload(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/** A saved result: from the drive it went to, or the box's stored copy. */
async function downloadSaved(
  save: { name?: string | null; path?: string | null; transferred?: boolean },
  drive: string,
): Promise<boolean> {
  if (save.transferred && save.path) {
    const doc = await openDriveDocument(save.path, drive || undefined);
    if (!doc.ok || !doc.blob) return false;
    await blobDownload(doc.blob, baseName(save.path));
    return true;
  }
  if (!save.name) return false;
  const dl = await downloadGenerated({ data: { name: save.name, drive: drive || undefined } });
  if (!dl.ok || !dl.contentB64) return false;
  const bytes = Uint8Array.from(atob(dl.contentB64), (ch) => ch.charCodeAt(0));
  await blobDownload(
    new Blob([bytes], { type: dl.contentType || "application/octet-stream" }),
    dl.name || save.name,
  );
  return true;
}

export function saveReasonText(reason: string, tm: Tm): string {
  switch (reason) {
    case "no-channel":
      return tm("The file was not put on a drive (there is no drive connection from here).");
    case "no-drive":
      return tm(
        "The file was not put on a drive (the app was not opened from a ViVeSecBox room with a drive).",
      );
    case "not_allowed":
      return tm("You may not write into this room.");
    case "type_not_allowed":
      return tm("This room does not accept this file type.");
    case "out_of_scope":
      return tm("The result folder is outside your rooms.");
    case "parent_is_file":
      return tm("A file stands where the result folder should be.");
    case "exists":
      return tm("A file of that name already exists.");
    default:
      return tm("The drive did not take the file ({reason}).").replace("{reason}", reason);
  }
}

function SaveLine({ save, drive }: { save: OfficeTaskSave | OfficeSaveResult; drive: string }) {
  const { tm } = useLang();
  const [busy, setBusy] = useState(false);
  const fmt = (save.format || "").toUpperCase();
  const where =
    save.transferred && save.path
      ? tm("Saved to {path}.").replace("{path}", savedWhere(save.path, save, drive))
      : `${saveReasonText(save.reason || "", tm)} ${tm("The file can be downloaded here.")}`;
  return (
    <div className="flex flex-wrap items-center gap-2 text-[12px]">
      {fmt === "XLSX" ? (
        <FileSpreadsheet className="h-3.5 w-3.5 shrink-0 text-emerald-700 dark:text-emerald-300" />
      ) : (
        <FileText className="h-3.5 w-3.5 shrink-0" style={{ color: ACCENT_TEXT }} />
      )}
      <span className="font-medium">{fmt}</span>
      <span className="min-w-0 flex-1 text-ink/65">{where}</span>
      <button
        type="button"
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          const ok = await downloadSaved(save, drive);
          setBusy(false);
          if (!ok) toast.error(tm("The file could not be downloaded."));
        }}
        className={BUTTON}
      >
        {busy ? (
          <Loader2 className="h-3.5 w-3.5 animate-spin" />
        ) : (
          <Download className="h-3.5 w-3.5" />
        )}
        {tm("Download")}
      </button>
    </div>
  );
}

/** The slides of a task's deck as the box draws them, before anything is saved. The
 *  pictures are fetched only when asked: drawing a deck takes a few seconds. */
function DeckPreview({
  jobId,
  drive,
  output,
  label,
}: {
  jobId: string;
  drive: string;
  output: "template" | "report" | undefined;
  label: string;
}) {
  const { tm } = useLang();
  const [pages, setPages] = useState<string[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState("");
  const [open, setOpen] = useState<number | null>(null);

  async function load() {
    setLoading(true);
    setFailed("");
    try {
      const res = await previewOfficeTask(
        jobId,
        output,
        drive || undefined,
        -new Date().getTimezoneOffset(),
      );
      setPages(res.pages);
      setOpen(res.pages.length ? 0 : null);
    } catch (err) {
      const code = err instanceof AdapterError ? err.code : undefined;
      setFailed(
        code === "preview_unavailable" || code === "preview_off"
          ? tm("The slide preview is not available now. The file can still be saved.")
          : officeErrorText(err, tm, drive),
      );
    } finally {
      setLoading(false);
    }
  }

  if (pages === null) {
    return (
      <div className="space-y-1.5">
        <button type="button" onClick={() => void load()} disabled={loading} className={BUTTON}>
          {loading ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <Presentation className="h-3.5 w-3.5" />
          )}
          {loading ? tm("Drawing the slides…") : label}
        </button>
        {failed && <div className={NOTE_AMBER}>{failed}</div>}
      </div>
    );
  }
  if (!pages.length) {
    return <div className={NOTE_AMBER}>{tm("The deck has no slides to show.")}</div>;
  }
  const current = open ?? 0;
  const slideOf = (n: number) =>
    tm("Slide {n} of {total}")
      .replace("{n}", String(n + 1))
      .replace("{total}", String(pages.length));
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2 text-[11.5px] text-ink/60">
        <Presentation className="h-3.5 w-3.5" />
        <span className="min-w-0 flex-1">
          {tm("Slide preview: this is how the saved file will look.")}
        </span>
        <button type="button" onClick={() => setPages(null)} className={BUTTON}>
          <X className="h-3 w-3" />
          {tm("Close the preview")}
        </button>
      </div>
      <figure className="space-y-1.5">
        <img
          src={pages[current]}
          alt={slideOf(current)}
          className="w-full rounded-md border border-ink/15 bg-white"
        />
        <figcaption className="flex items-center gap-2 text-[11.5px] text-ink/60">
          <button
            type="button"
            onClick={() => setOpen(Math.max(0, current - 1))}
            disabled={current === 0}
            className={BUTTON}
            aria-label={tm("Previous slide")}
          >
            <ChevronLeft className="h-3.5 w-3.5" />
          </button>
          <span className="min-w-0 flex-1 text-center">{slideOf(current)}</span>
          <button
            type="button"
            onClick={() => setOpen(Math.min(pages.length - 1, current + 1))}
            disabled={current === pages.length - 1}
            className={BUTTON}
            aria-label={tm("Next slide")}
          >
            <ChevronRight className="h-3.5 w-3.5" />
          </button>
        </figcaption>
      </figure>
      <div className="grid grid-cols-3 gap-1.5 sm:grid-cols-4">
        {pages.map((src, index) => (
          <button
            key={index}
            type="button"
            onClick={() => setOpen(index)}
            aria-label={slideOf(index)}
            aria-current={index === current}
            className={`overflow-hidden rounded border bg-white ${
              index === current ? "border-ink/60 ring-1 ring-ink/40" : "border-ink/15"
            }`}
          >
            <img src={src} alt="" className="block w-full" loading="lazy" />
          </button>
        ))}
      </div>
    </div>
  );
}

export function OfficeTaskPanel({ jobId }: { jobId: string }) {
  const { tm, lang } = useLang();
  const ctx = useOffice();
  const { view, error, refresh } = useOfficeTask(jobId, ctx.drive);
  const { stopping, stop } = useStop(jobId, ctx.drive, refresh);
  const [answering, setAnswering] = useState(false);
  const [refining, setRefining] = useState(false);
  const [approving, setApproving] = useState(false);
  const [saving, setSaving] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [actionError, setActionError] = useState("");

  if (!view) {
    return (
      <div className="p-4 text-[12px] text-ink/60">
        {error ? (
          <div className={NOTE_ERROR}>{officeErrorText(error, tm, ctx.drive)}</div>
        ) : (
          <Loader2 className="h-4 w-4 animate-spin text-ink/50" />
        )}
      </div>
    );
  }

  const live = isLive(view);
  const openQuestions = view.questions.filter((q) => !q.status || q.status === "open");
  const asking =
    view.status === "done" &&
    view.taskStatus === "question" &&
    !view.answeredBy &&
    openQuestions.length > 0;
  const approvable =
    view.status === "done" &&
    Boolean(view.draft) &&
    (view.taskStatus === "done" || view.taskStatus === "partial");
  const paramEntries = Object.entries(view.params);
  const finished = !live && view.status !== "queued" && view.status !== "running";
  // E32: the filled sample is saved as the sample's own format; the own report
  // only when it was asked for or when nothing was filled. A box that names no
  // outputs (an older one) offers the report alone.
  const filledSample = view.outputs.includes("template") && view.template?.status === "filled";
  const reportSave = view.outputs.length === 0 || view.outputs.includes("report");
  // the format the request names is the one to save, shown first and highlighted
  const asked = requestedFormat(view.query) ?? requestedFormat(view.rootQuery);

  async function refine(
    text: string,
    change: { sample?: TaskSample | null; withReport?: boolean } = {},
  ): Promise<boolean> {
    setRefining(true);
    setActionError("");
    try {
      const sub = await refineOfficeTask({
        jobId,
        query: text,
        lang,
        drive: ctx.drive || undefined,
        profile: ctx.profile,
        ...change,
      });
      ctx.onRefined(sub, text, view?.title || view?.query || undefined, jobId);
      return true;
    } catch (err) {
      if (isPurposeError(err)) ctx.onPurpose();
      setActionError(officeErrorText(err, tm, ctx.drive));
      refresh();
      return false;
    } finally {
      setRefining(false);
    }
  }

  /** The box's suggested sample, confirmed: the same request runs again with it. */
  async function confirmSample(path: string) {
    setConfirming(true);
    await refine(view?.query ?? "", { sample: { path } });
    setConfirming(false);
  }

  async function sendAnswers(answers: Record<string, string>, pack: WorkPack) {
    setAnswering(true);
    setActionError("");
    try {
      const sub = await answerOfficeTask(jobId, answers, ctx.drive || undefined, pack);
      ctx.onContinued(sub, view?.query ?? "", view?.title ?? undefined, jobId);
    } catch (err) {
      if (isPurposeError(err)) ctx.onPurpose();
      setActionError(officeErrorText(err, tm, ctx.drive));
      refresh();
    } finally {
      setAnswering(false);
    }
  }

  async function approve() {
    setApproving(true);
    setActionError("");
    try {
      const approved = await approveOfficeTask(jobId, ctx.drive || undefined);
      announceApprovedSchedules(approved.schedules, tm);
    } catch (err) {
      setActionError(officeErrorText(err, tm, ctx.drive));
    } finally {
      setApproving(false);
      refresh();
    }
  }

  async function save(output: "template" | "report", format?: "docx" | "xlsx" | "pptx" | "pdf") {
    const busy = output === "template" ? "template" : (format ?? "docx");
    setSaving(busy);
    setActionError("");
    try {
      const res = await saveOfficeTask(
        jobId,
        output === "template" ? undefined : format,
        ctx.drive || undefined,
        -new Date().getTimezoneOffset(),
        // a box that told no outputs (an older one) saves the report as it always did
        view?.outputs.length ? output : undefined,
      );
      toast.success(
        res.transferred && res.path
          ? tm("Saved to {path} as {format}.")
              .replace("{path}", savedWhere(res.path, res, ctx.drive))
              .replace("{format}", (res.format || format || "").toUpperCase())
          : tm("The file is ready to download."),
      );
    } catch (err) {
      setActionError(officeErrorText(err, tm, ctx.drive));
    } finally {
      setSaving(null);
      refresh();
    }
  }

  return (
    <div className="space-y-3 p-3">
      <div className="space-y-1.5">
        <div className="text-[11px] font-semibold uppercase tracking-wide text-ink/40">
          {view.scheduleId ? tm("Scheduled task run") : tm("Task on files")}
        </div>
        {view.scheduleId && view.schedule && (
          <div
            className={
              view.schedule.outcome === "saved"
                ? "text-[12px] text-emerald-800 dark:text-emerald-200"
                : NOTE_AMBER
            }
          >
            {scheduleOutcomeText(
              view.schedule,
              tm,
              view.schedule.path ? relPath(view.schedule.path, ctx.drive) : undefined,
            )}
            {lateText(view.schedule, tm) && <> {lateText(view.schedule, tm)}</>}
          </div>
        )}
        {view.title && view.refines && (
          <div className="text-[13px] font-semibold text-ink">
            {refinementTitle(view.title, tm)}
          </div>
        )}
        <div className="text-[13px] text-ink">{view.query}</div>
        {view.rootQuery && view.rootQuery !== view.query && (
          <div className="text-[11.5px] text-ink/60">
            {tm("Original request: {query}").replace("{query}", view.rootQuery)}
          </div>
        )}
        {view.withContext && (
          <div className="text-[11.5px] text-ink/60">
            {tm("Read together with the conversation and the previous result.")}
          </div>
        )}
        {(view.refines || view.refinedBy) && (
          <div className="flex flex-wrap gap-2">
            {view.refines && (
              <button
                type="button"
                onClick={() => ctx.openTask(view.refines as string)}
                className={BUTTON}
              >
                {tm("Open the earlier task")}
                <ChevronRight className="h-3.5 w-3.5" />
              </button>
            )}
            {view.refinedBy && (
              <button
                type="button"
                onClick={() => ctx.openTask(view.refinedBy as string)}
                className={BUTTON}
              >
                {tm("Open the refined task")}
                <ChevronRight className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        )}
        {view.items.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {view.items.map((item) => (
              <span
                key={item}
                className="inline-flex max-w-full items-center gap-1 rounded-full border border-ink/15 px-2 py-0.5 text-[11px]"
                title={item}
              >
                <Folder className="h-3 w-3 shrink-0" style={{ color: ACCENT_TEXT }} />
                <span className="truncate">{relPath(item, ctx.drive)}</span>
                <DriveTag path={item} />
              </span>
            ))}
          </div>
        )}
        {paramEntries.length > 0 && (
          <div className="text-[11.5px] text-ink/60">
            {tm("Parameters")}:{" "}
            {paramEntries.map(([name, value]) => `${name} = ${String(value)}`).join(", ")}
          </div>
        )}
        <SampleSummary
          view={view}
          canConfirm={finished && !asking}
          confirming={confirming}
          onConfirm={(path) => void confirmSample(path)}
        />
      </div>

      <div className="rounded-xl border border-ink/10 bg-ink/[0.04] p-3">
        <div className="flex items-center gap-2 text-[12px]">
          {live && <Loader2 className="h-3.5 w-3.5 animate-spin text-brand-soft" />}
          <span className="min-w-0 flex-1">{taskStatusText(view, tm)}</span>
          {live && !view.cancelRequested && (
            <button
              type="button"
              onClick={() => void stop()}
              disabled={stopping}
              className={BUTTON}
            >
              <Square className="h-3 w-3" />
              {tm("Stop")}
            </button>
          )}
        </div>
        {live && !view.cancelRequested && estimateText(view.estimate, tm) && (
          <div className="mt-1 text-[11px] text-ink/50">{estimateText(view.estimate, tm)}</div>
        )}
        {view.steps.length > 0 && (
          <ol className="mt-2 space-y-1">
            {view.steps.map((step, index) => (
              <li key={step.name ?? index} className="flex items-start gap-2 text-[12px]">
                <span className="mt-0.5">{stepIcon(step.status)}</span>
                <span className={step.status === "done" ? "text-ink/80" : "text-ink/60"}>
                  {step.title || tm("Step {n}").replace("{n}", String(index + 1))}
                </span>
              </li>
            ))}
          </ol>
        )}
        {view.answeredBy && (
          <button
            type="button"
            onClick={() => ctx.openTask(view.answeredBy as string)}
            className={`${BUTTON} mt-2`}
          >
            {tm("Open the continued task")}
            <ChevronRight className="h-3.5 w-3.5" />
          </button>
        )}
      </div>

      {asking && (
        <QuestionForm
          key={jobId}
          questions={openQuestions}
          drive={ctx.drive}
          disabled={answering}
          onSend={sendAnswers}
        />
      )}

      {view.questionLimit && view.status === "done" && (
        <div className="rounded-xl border border-amber-300/40 bg-amber-400/10 p-3 text-[12px] text-amber-900 dark:text-amber-50">
          {tm(
            "The task's questions were answered {n} times, so it no longer stopped to ask: what was still open was computed with the assumed answer. Check the open questions in the result.",
          ).replace("{n}", String(view.questionLimit))}
        </div>
      )}

      {actionError && <div className={NOTE_ERROR}>{actionError}</div>}

      {view.pack && <PackNotes pack={view.pack} drive={ctx.drive} />}

      {view.template && <TemplateResultBox view={view} />}

      {view.draft && (
        <TaskPreview
          draft={view.draft}
          fallbackLang={lang.toLowerCase()}
          label={
            view.taskStatus === "empty" || view.taskStatus === "failed"
              ? tm("No result: the reason and what is missing")
              : view.saves.length > 0
                ? tm("Approved result — saved")
                : view.approved
                  ? tm("Approved result — not saved yet")
                  : tm("Draft — not saved yet")
          }
        />
      )}

      {approvable && (
        <div className="space-y-2 rounded-xl border border-ink/10 bg-ink/[0.04] p-3">
          {view.deckPreview && filledSample && view.template?.format === "pptx" && (
            <DeckPreview
              key={`${jobId}-template`}
              jobId={jobId}
              drive={ctx.drive}
              output="template"
              label={tm("Preview the slides of the filled sample")}
            />
          )}
          {view.deckPreview && reportSave && (
            <DeckPreview
              key={`${jobId}-report`}
              jobId={jobId}
              drive={ctx.drive}
              output={view.outputs.length ? "report" : undefined}
              label={tm("Preview the slides (PPTX)")}
            />
          )}
          {!view.approved ? (
            <>
              <div className="text-[12px] text-ink/70">
                {tm("Check the result above. It can be saved only after you approved it.")}
              </div>
              <PrimaryButton onClick={() => void approve()} disabled={approving}>
                {approving ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Check className="h-3.5 w-3.5" />
                )}
                {tm("Approve the result")}
              </PrimaryButton>
            </>
          ) : (
            <>
              <div className="flex items-center gap-1.5 text-[12px] text-emerald-800 dark:text-emerald-200">
                <Check className="h-3.5 w-3.5" />
                {view.approved.schedule_id && view.approved.at
                  ? tm("Saved by the schedule at {time}, without human approval.").replace(
                      "{time}",
                      formatDateTime(view.approved.at * 1000, lang),
                    )
                  : view.approved.at
                    ? tm("Approved at {time}.").replace(
                        "{time}",
                        formatDateTime(view.approved.at * 1000, lang),
                      )
                    : tm("Approved.")}
              </div>
              <div className="space-y-2">
                {filledSample && (
                  <PrimaryButton onClick={() => void save("template")} disabled={saving !== null}>
                    {saving === "template" ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <FileText className="h-3.5 w-3.5" />
                    )}
                    {tm("Save the filled sample ({format})").replace(
                      "{format}",
                      (view.template?.format ?? "").toUpperCase(),
                    )}
                  </PrimaryButton>
                )}
                {reportSave && (
                  <div className="space-y-1.5">
                    {filledSample && (
                      <div className="text-[11.5px] text-ink/60">
                        {tm("The task's own report, with the computation trail and the controls:")}
                      </div>
                    )}
                    {asked && (
                      <div className="text-[11.5px] text-ink/60">
                        {tm("Asked for in the request: {format}").replace(
                          "{format}",
                          asked.toUpperCase(),
                        )}
                      </div>
                    )}
                    <div className="flex flex-wrap gap-2">
                      {(["docx", "xlsx", "pptx", "pdf"] as ("docx" | "xlsx" | "pptx" | "pdf")[])
                        .sort((a, b) => Number(b === asked) - Number(a === asked))
                        .map((format) => {
                          const Icon = format === "xlsx" ? FileSpreadsheet : FileText;
                          const label =
                            format === "docx"
                              ? tm("Save as DOCX")
                              : format === "xlsx"
                                ? tm("Save as XLSX")
                                : format === "pdf"
                                  ? tm("Save as PDF")
                                  : tm("Save as PPTX");
                          const Button =
                            !asked || format === asked ? PrimaryButton : SecondaryButton;
                          return (
                            <Button
                              key={format}
                              onClick={() => void save("report", format)}
                              disabled={saving !== null}
                            >
                              {saving === format ? (
                                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                              ) : (
                                <Icon className="h-3.5 w-3.5" />
                              )}
                              {label}
                            </Button>
                          );
                        })}
                    </div>
                  </div>
                )}
              </div>
              {view.saves.length > 0 && (
                <div className="space-y-1.5 border-t border-ink/10 pt-2">
                  {[...view.saves].reverse().map((s, index) => (
                    <SaveLine key={`${s.at ?? index}-${s.format}`} save={s} drive={ctx.drive} />
                  ))}
                </div>
              )}
              {!view.scheduleId && (
                <div className="border-t border-ink/10 pt-2">
                  <ScheduleButton view={view} drive={ctx.drive} />
                </div>
              )}
            </>
          )}
        </div>
      )}

      {finished && !asking && (
        <RefineForm key={jobId} disabled={refining} view={view} onSend={refine} />
      )}
    </div>
  );
}

/** The files the box left out of the pack or could not read. */
function PackNotes({ pack, drive }: { pack: NonNullable<OfficeTaskView["pack"]>; drive: string }) {
  const { tm } = useLang();
  const unreadable = pack.files.filter((f) => f.status && f.status !== "ready");
  // The sample is not data on purpose; the task's sample line says so (E32).
  const skipped = pack.skipped.filter((f) => f.reason !== "sample");
  if (!unreadable.length && !skipped.length) return null;
  return (
    <div className={NOTE_AMBER}>
      <div className="font-medium">{tm("Not read by the task")}</div>
      <ul className="mt-1 list-disc space-y-0.5 pl-4">
        {unreadable.map((f) => {
          const coded = f.reason_code ? UNREADABLE_CODES[f.reason_code] : undefined;
          const reason = coded ? tm(coded) : f.reason;
          return (
            <li key={f.path}>
              {relPath(f.path, drive)} <DriveTag path={f.path} />
              {reason ? ` (${reason})` : ""}
            </li>
          );
        })}
        {skipped.map((f) => (
          <li key={f.path}>
            {relPath(f.path, drive)} <DriveTag path={f.path} />
            {f.reason ? ` (${tm(REASONS[f.reason] ?? f.reason)})` : ""}
          </li>
        ))}
      </ul>
    </div>
  );
}

/* ---------- The draft, as the box wrote it ---------- */

type Rec = Record<string, unknown>;
const recs = (v: unknown): Rec[] =>
  Array.isArray(v) ? (v.filter((x) => x && typeof x === "object") as Rec[]) : [];
const strs = (v: unknown): string[] =>
  Array.isArray(v) ? v.filter((x) => typeof x === "string" && x) : [];
const text = (v: unknown) =>
  typeof v === "string" ? v : v === null || v === undefined ? "" : String(v);

/** **bold** spans of a line; the rest stays plain text. */
function inline(line: string) {
  const parts = line.split(/(\*\*[^*]+\*\*)/g);
  return parts.map((part, i) =>
    part.startsWith("**") && part.endsWith("**") && part.length > 4 ? (
      <strong key={i}>{part.slice(2, -2)}</strong>
    ) : (
      <span key={i}>{part}</span>
    ),
  );
}

function Paragraphs({ value }: { value: string }) {
  const blocks: React.ReactNode[] = [];
  let bullets: string[] = [];
  const flush = () => {
    if (bullets.length) {
      blocks.push(
        <ul key={`u${blocks.length}`} className="list-disc space-y-0.5 pl-5">
          {bullets.map((b, i) => (
            <li key={i}>{inline(b)}</li>
          ))}
        </ul>,
      );
      bullets = [];
    }
  };
  for (const raw of value.split("\n")) {
    const line = raw.trimEnd();
    const bullet = /^\s*[-*•]\s+(.*)$/.exec(line);
    if (bullet) {
      bullets.push(bullet[1]);
      continue;
    }
    flush();
    if (!line.trim()) continue;
    const heading = /^#{1,6}\s+(.*)$/.exec(line);
    blocks.push(
      heading ? (
        <div key={`h${blocks.length}`} className="font-semibold">
          {inline(heading[1])}
        </div>
      ) : (
        <p key={`p${blocks.length}`}>{inline(line)}</p>
      ),
    );
  }
  flush();
  return <div className="space-y-1.5 text-[12.5px] leading-relaxed text-ink/85">{blocks}</div>;
}

function PreviewTable({
  table,
  lang,
  codes,
}: {
  table: Rec;
  lang: string;
  codes: Record<string, string>;
}) {
  const { tm } = useLang();
  const columns = Array.isArray(table.columns) ? table.columns.map(text) : [];
  const rows = Array.isArray(table.rows) ? (table.rows.filter(Array.isArray) as unknown[][]) : [];
  const formats = columnFormats(
    Array.isArray(table.formats) ? table.formats.map(text) : [],
    rows,
    columns.length,
    columns,
  );
  const shown = rows.slice(0, PREVIEW_ROWS);
  const numeric = formats.map((fmt) => /^(number|percent|points):/.test(fmt));
  // R-M4: the origin as the report words it, never "tested" or "untested".
  const origin = text(table.origin_text);
  return (
    <div className="rounded-xl border border-ink/10 bg-ink/[0.02] p-2.5">
      <div className="mb-1.5 flex flex-wrap items-center gap-2">
        <div className="text-[12.5px] font-semibold text-ink">
          {text(table.name) || text(table.id)}
        </div>
      </div>
      <div className="max-h-[420px] overflow-auto rounded-lg border border-ink/10">
        <table className="w-full border-collapse text-[11.5px]">
          <thead className="sticky top-0 bg-surface-2">
            <tr>
              {columns.map((c, i) => (
                <th
                  key={i}
                  className={`border-b border-ink/10 px-2 py-1 font-semibold ${numeric[i] ? "text-right" : "text-left"}`}
                >
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map((row, r) => (
              <tr key={r} className="odd:bg-ink/[0.02]">
                {columns.map((_, i) => (
                  <td
                    key={i}
                    className={`whitespace-nowrap border-b border-ink/5 px-2 py-0.5 tabular-nums ${numeric[i] ? "text-right" : "text-left"}`}
                  >
                    {cellText(row[i], formats[i], lang, codes)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="mt-1.5 text-[11px] italic text-ink/55">
        {origin || tm("{n} rows.").replace("{n}", String(rows.length))}
        {rows.length > shown.length &&
          ` ${tm("The preview shows the first {shown}; every row is in the XLSX workbook.").replace(
            "{shown}",
            String(shown.length),
          )}`}
      </div>
    </div>
  );
}

function PreviewSection({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-1.5">
      <h4 className="text-[11px] font-semibold uppercase tracking-wide text-ink/45">{title}</h4>
      {children}
    </section>
  );
}

const PARAM_SOURCES: Record<string, string> = {
  request: "from the request",
  document: "from a document",
  method: "from the method",
  answer: "from your answer",
  user: "given by you",
  default: "default",
  assumption: "assumed",
  unverified: "not verified",
  box: "the box's date",
};

function controlText(control: Rec, tm: Tm) {
  const status = text(control.status);
  if (status === "passed") return tm("passed");
  if (status === "failed") {
    if (!Number(control.rows)) return tm("not met");
    return tm("failed: {n} rows break it").replace("{n}", text(control.rows) || "0");
  }
  if (status === "skipped") return tm("skipped: the method's own checks cover it");
  if (status === "vacuous") return tm("not checked: its query tested no row of the result");
  return tm("not checked");
}

function controlSummary(controls: Rec[], tm: Tm) {
  const passed = controls.filter((c) => text(c.status) === "passed").length;
  const failed = controls.filter((c) => text(c.status) === "failed").length;
  const n = String(controls.length);
  if (passed === controls.length)
    return tm("{n} checks of the result, all passed.").replace("{n}", n);
  return tm("{n} checks of the result: {passed} passed, {failed} not met, {other} not checked.")
    .replace("{n}", n)
    .replace("{passed}", String(passed))
    .replace("{failed}", String(failed))
    .replace("{other}", String(controls.length - passed - failed));
}

export function TaskPreview({
  draft,
  fallbackLang,
  label,
}: {
  draft: Rec;
  fallbackLang: string;
  label?: string;
}) {
  const { tm } = useLang();
  const lang = ["en", "hu", "da", "de"].includes(text(draft.lang))
    ? text(draft.lang)
    : fallbackLang;
  const codes =
    draft.codes && typeof draft.codes === "object" ? (draft.codes as Record<string, string>) : {};
  const tables = recs(draft.tables);
  const byId = new Map(tables.map((t) => [text(t.id), t]));
  const sections = recs(draft.sections);
  const referenced = new Set(sections.flatMap((s) => strs(s.tables)));
  const loose = tables.filter((t) => !referenced.has(text(t.id)));
  const parameters = recs(draft.parameters);
  const controls = recs(draft.controls);
  const assumptions = strs(draft.assumptions);
  const notCovered = strs(draft.not_covered);
  const questions = recs(draft.open_questions);
  const notComputed = recs(draft.not_computed);
  const methods = recs(draft.methods);
  const sources = (draft.sources && typeof draft.sources === "object" ? draft.sources : {}) as Rec;
  const sourceTables = recs(sources.tables);
  const sourceDocs = strs(sources.documents);
  const trace = (draft.trace && typeof draft.trace === "object" ? draft.trace : {}) as Rec;
  const traceSteps = recs(trace.steps);
  const traceRecipes = recs(trace.recipes);
  const status = text(draft.status);

  return (
    <div className="space-y-4 rounded-xl border border-ink/10 p-3">
      <div className="space-y-1">
        <div className="text-[11px] font-semibold uppercase tracking-wide text-ink/40">
          {label || tm("Draft — not saved yet")}
        </div>
        <h3 className="text-[15px] font-semibold text-ink">
          {text(draft.title) || tm("Task result")}
        </h3>
        {text(draft.status_line) && (
          <div className={status === "done" ? "text-[12px] text-ink/65" : `${NOTE_AMBER} !py-1.5`}>
            {text(draft.status_line)}
          </div>
        )}
        {text(draft.stop_line) && <div className={NOTE_ERROR}>{text(draft.stop_line)}</div>}
      </div>

      {text(draft.summary) && <Paragraphs value={text(draft.summary)} />}

      {sections.map((section, index) => (
        <div key={index} className="space-y-2">
          {text(section.heading) && (
            <h4 className="text-[13px] font-semibold text-ink">{text(section.heading)}</h4>
          )}
          {text(section.text) && <Paragraphs value={text(section.text)} />}
          {strs(section.tables).map((id) => {
            const table = byId.get(id);
            return table ? <PreviewTable key={id} table={table} lang={lang} codes={codes} /> : null;
          })}
        </div>
      ))}

      {loose.length > 0 && (
        <PreviewSection title={tm("Result tables")}>
          {loose.map((table) => (
            <PreviewTable key={text(table.id)} table={table} lang={lang} codes={codes} />
          ))}
        </PreviewSection>
      )}

      {parameters.length > 0 && (
        <PreviewSection title={tm("Parameters")}>
          <ul className="space-y-0.5 text-[12px]">
            {parameters.map((p, i) => (
              <li key={i}>
                <span className="font-medium">{text(p.label ?? p.name)}</span> ={" "}
                {text(p.shown) ||
                  (isNumber(p.value) ? numberText(p.value, lang) : text(p.value_text))}
                {text(p.unit_label ?? p.unit) && ` ${text(p.unit_label ?? p.unit)}`}
                {text(p.source) && (
                  <span className="text-ink/50">
                    {" "}
                    ({tm(PARAM_SOURCES[text(p.source)] ?? text(p.source))})
                  </span>
                )}
              </li>
            ))}
          </ul>
        </PreviewSection>
      )}

      {controls.length > 0 && (
        <PreviewSection title={tm("Controls")}>
          {/* 42/7 (AE6): one summary line; the raw control rows only on demand */}
          <p className="text-[12px] text-ink/75">{controlSummary(controls, tm)}</p>
          <details className="rounded-lg border border-ink/10 p-2">
            <summary className="cursor-pointer text-[11px] text-ink/55">
              {tm("Show the checks")}
            </summary>
            <ul className="mt-2 space-y-1 text-[12px]">
              {controls.map((c, i) => (
                <li key={i} className="flex items-start gap-2">
                  <span className="mt-0.5">
                    {stepIcon(
                      text(c.status) === "passed"
                        ? "done"
                        : text(c.status) === "failed"
                          ? "failed"
                          : "skipped",
                    )}
                  </span>
                  <span className="min-w-0">
                    <span className="text-ink/85">{text(c.rule)}</span>{" "}
                    <span className="text-ink/50">
                      ({tm(text(c.kind) === "method" ? "method check" : "task control")}:{" "}
                      {controlText(c, tm)})
                    </span>
                  </span>
                </li>
              ))}
            </ul>
          </details>
        </PreviewSection>
      )}

      {notComputed.length > 0 && (
        <PreviewSection title={tm("Not computed")}>
          <ul className="list-disc space-y-0.5 pl-5 text-[12px] text-rose-800 dark:text-rose-200">
            {(Array.isArray(draft.not_computed_lines)
              ? strs(draft.not_computed_lines)
              : notComputed.filter((n) => n.titled !== false).map((n) => text(n.title))
            ).map((line, i) => (
              <li key={i}>{line}</li>
            ))}
          </ul>
        </PreviewSection>
      )}

      {assumptions.length > 0 && (
        <PreviewSection title={tm("Assumptions")}>
          <ul className="list-disc space-y-0.5 pl-5 text-[12px]">
            {assumptions.map((a, i) => (
              <li key={i}>{a}</li>
            ))}
          </ul>
        </PreviewSection>
      )}

      {notCovered.length > 0 && (
        <PreviewSection title={tm("Not covered")}>
          <ul className="list-disc space-y-0.5 pl-5 text-[12px]">
            {notCovered.map((a, i) => (
              <li key={i}>{a}</li>
            ))}
          </ul>
        </PreviewSection>
      )}

      {questions.length > 0 && (
        <PreviewSection title={tm("Open questions")}>
          <ul className="list-disc space-y-0.5 pl-5 text-[12px]">
            {questions.map((q, i) => (
              <li key={i}>
                {text(q.question)}
                {text(q.kind) === "missing_input" ? (
                  <span className="text-ink/55"> {tm("No source, left open")}</span>
                ) : (
                  text(q.status) === "assumed" &&
                  text(q.answer) && (
                    <span className="text-ink/55">
                      {" "}
                      {tm("Assumed answer: {answer}").replace(
                        "{answer}",
                        isNumber(q.answer) ? cellText(q.answer, "auto", lang) : text(q.answer),
                      )}
                    </span>
                  )
                )}
              </li>
            ))}
          </ul>
        </PreviewSection>
      )}

      {methods.length > 0 && (
        <PreviewSection title={tm("Methods")}>
          <ul className="list-disc space-y-0.5 pl-5 text-[12px]">
            {methods.map((m, i) => (
              <li key={i}>{text(m.note) || text(m.title)}</li>
            ))}
          </ul>
        </PreviewSection>
      )}

      {(sourceTables.length > 0 || sourceDocs.length > 0) && (
        <PreviewSection title={tm("Sources")}>
          <ul className="list-disc space-y-0.5 pl-5 text-[12px]">
            {sourceTables.map((s, i) => (
              <li key={`t${i}`}>
                {[text(s.path), text(s.sheet)].filter(Boolean).join(", ") || text(s.table)}:{" "}
                {tm("{n} rows").replace("{n}", text(s.rows) || "0")}
              </li>
            ))}
            {sourceDocs.map((d) => (
              <li key={d}>
                {d} ({tm("document")})
              </li>
            ))}
          </ul>
        </PreviewSection>
      )}

      {(traceSteps.length > 0 || traceRecipes.length > 0) && (
        <details className="rounded-lg border border-ink/10 p-2">
          <summary className="cursor-pointer text-[11px] font-semibold uppercase tracking-wide text-ink/45">
            {tm("Trace")}
          </summary>
          <div className="mt-2 space-y-2">
            {traceRecipes.map((r, i) => (
              <div key={`r${i}`} className="text-[12px]">
                <div className="font-medium">
                  {text(r.method)} v{text(r.version)} · {text(r.status)}
                </div>
                <ul className="list-disc pl-5 text-ink/70">
                  {recs(r.steps).map((s, j) => (
                    <li key={j}>
                      {text(s.title) || text(s.name)}
                      {s.rows !== undefined &&
                        s.rows !== null &&
                        ` · ${tm("{n} rows").replace("{n}", text(s.rows))}`}
                    </li>
                  ))}
                </ul>
              </div>
            ))}
            {traceSteps.map((s, i) => (
              <div key={`s${i}`} className="space-y-1 text-[12px]">
                <div className="flex items-center gap-1.5">
                  {stepIcon(text(s.status))}
                  <span className="font-medium">{text(s.title) || text(s.name)}</span>
                  {s.rows !== undefined && s.rows !== null && (
                    <span className="text-ink/50">
                      · {tm("{n} rows").replace("{n}", text(s.rows))}
                    </span>
                  )}
                </div>
                {text(s.error) && (
                  <div className="text-rose-800 dark:text-rose-200">{text(s.error)}</div>
                )}
                {text(s.sql) && (
                  <pre className="max-h-40 overflow-auto whitespace-pre-wrap rounded-md bg-ink/[0.05] p-2 text-[11px] text-ink/75">
                    {text(s.sql)}
                  </pre>
                )}
              </div>
            ))}
          </div>
        </details>
      )}
    </div>
  );
}

/* ---------- A8b: the proposal card and the offer under a chat answer ---------- */

/** The folders and files a proposal starts with: a whole folder stays a folder
 *  while all of its files are kept. */
function proposalPick(proposal: OfficeProposal, selected: Set<string>) {
  const folders: string[] = [];
  const files: string[] = [];
  for (const group of proposal.groups) {
    const kept = group.files.filter((f) => selected.has(f));
    if (group.whole && kept.length === group.files.length) folders.push(group.folder);
    else files.push(...kept);
  }
  // W1: the unselected files the user added.
  files.push(...proposal.doubtful.filter((f) => selected.has(f) && !files.includes(f)));
  return { folders, files };
}

export function ProposalCard({
  proposal,
  answerOnDismiss = false,
  sample: initialSample,
}: {
  proposal: OfficeProposal;
  /** The card stands instead of the answer (task mode): Dismiss asks for it. */
  answerOnDismiss?: boolean;
  /** The sample the chat answer was written on (E32 S6): the task follows it too. */
  sample?: string;
}) {
  const { tm, lang } = useLang();
  const ctx = useOffice();
  const [selected, setSelected] = useState<Set<string>>(() => new Set(proposal.files));
  const [params, setParams] = useState<ParamRow[]>(() =>
    proposal.params.map((p) => ({ name: p.name, value: p.value })),
  );
  const [sample, setSample] = useState<SampleChoice | null>(
    initialSample ? { kind: "path", path: initialSample } : null,
  );
  const [withReport, setWithReport] = useState(false);
  const [declined, setDeclined] = useState<string | null>(null);
  const [state, setState] = useState<"open" | "busy" | "started" | "dismissed">("open");
  const [error, setError] = useState("");
  const expired = proposal.expires !== null && Date.now() / 1000 > proposal.expires;
  const closed = state === "started" || state === "dismissed" || expired;
  const samplePath = sample?.kind === "path" ? sample.path : null;
  const picked = [...selected];
  const guess = !sample ? predictSample(picked) : null;
  const dataMissing = samplePath !== null && picked.every((path) => path === samplePath);
  // R-K3: what one run reads of the selection, after the file types kept.
  const coverage = proposal.coverage;
  const [types, setTypes] = useState<string[]>([]);
  const [chosenRun, setChosenRun] = useState<RunMode | null>(null);
  const counted = types.length
    ? picked.filter((path) => types.includes(extensionOf(path))).length
    : picked.length;
  const overLimit = !!coverage && !coverage.inventory && counted > coverage.maxFiles;
  const run = coverage && overLimit ? effectiveRun(coverage, counted, chosenRun) : undefined;

  function toggle(path: string) {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });
  }

  function toggleGroup(files: string[]) {
    setSelected((current) => {
      const next = new Set(current);
      const all = files.every((f) => next.has(f));
      for (const f of files) {
        if (all) next.delete(f);
        else next.add(f);
      }
      return next;
    });
  }

  /** `repeat` (F2 "Run and schedule"): the rule the task repeats by once its first
   *  result is approved. Whether it started. */
  async function start(repeat?: OfficeScheduleChoice): Promise<boolean> {
    const { folders, files } = proposalPick(proposal, selected);
    setState("busy");
    setError("");
    try {
      const sub = await startOfficeProposal({
        proposalId: proposal.proposalId,
        folders,
        files,
        params: paramsDict(params),
        lang,
        drive: ctx.drive || undefined,
        drives: ctx.drives,
        profile: ctx.profile,
        sample: sampleParam(sample),
        withReport: sample ? withReport : undefined,
        run,
        types: types.length ? types : undefined,
        schedule: repeat,
      });
      setState("started");
      announceProposalSchedule(sub, tm);
      ctx.onStarted(sub, proposal.query);
      return true;
    } catch (err) {
      if (isPurposeError(err)) ctx.onPurpose();
      setError(officeErrorText(err, tm, ctx.drive));
      setState("open");
      return false;
    }
  }

  async function dismiss() {
    setState("busy");
    setError("");
    try {
      await dismissOfficeProposal(proposal.proposalId, ctx.drive || undefined);
      setState("dismissed");
      // R-M3: dismissing is no dead end, the request gets its chat answer.
      if (answerOnDismiss && proposal.query) ctx.onDismissed(proposal.query);
    } catch (err) {
      setError(officeErrorText(err, tm, ctx.drive));
      setState("open");
    }
  }

  const empty = proposal.files.length === 0;
  return (
    <div className="w-full max-w-[640px] space-y-2.5 rounded-xl border border-ink/10 bg-ink/[0.04] p-3">
      <div className="flex items-start gap-2">
        <Briefcase className="mt-0.5 h-4 w-4 shrink-0" style={{ color: ACCENT_TEXT }} />
        <div className="min-w-0 flex-1">
          <div className="text-[12px] font-semibold text-ink">
            {tm("Run as a task on these files?")}
          </div>
          <div className="text-[11.5px] text-ink/60">
            {tm(
              "A task reads the chosen files in full and computes the result from them. Nothing runs until you start it.",
            )}
          </div>
        </div>
      </div>

      {empty ? (
        <div className="space-y-2">
          <div className={NOTE_AMBER}>
            {tm(
              "No file matched the request (searched for: {words}). Choose the files yourself.",
            ).replace("{words}", proposal.keywords.join(", ") || "—")}
          </div>
          {!closed && (
            <button
              type="button"
              onClick={() => ctx.openWorkPack(proposal.query)}
              className={BUTTON}
            >
              <FolderOpen className="h-3.5 w-3.5" />
              {tm("Choose folders and files")}
            </button>
          )}
        </div>
      ) : (
        <div className="space-y-2">
          {proposal.groups.map((group) => {
            const all = group.files.every((f) => selected.has(f));
            return (
              <div key={group.folder} className="rounded-lg border border-ink/10 p-2">
                <label className="flex items-center gap-2 text-[12px] font-medium">
                  <input
                    type="checkbox"
                    checked={all}
                    disabled={closed || state === "busy"}
                    onChange={() => toggleGroup(group.files)}
                  />
                  <Folder className="h-3.5 w-3.5 shrink-0" style={{ color: ACCENT_TEXT }} />
                  <span className="truncate" title={group.folder}>
                    {relPath(group.folder, ctx.drive) || baseName(group.folder)}
                  </span>
                  <DriveTag path={group.folder} />
                  {group.whole && (
                    <span className="shrink-0 text-[11px] font-normal text-ink/50">
                      {tm("the whole folder, {n} files").replace("{n}", String(group.files.length))}
                    </span>
                  )}
                </label>
                <div className="mt-1 max-h-40 space-y-0.5 overflow-y-auto pl-6">
                  {group.files.map((file) => (
                    <label
                      key={file}
                      className="flex items-center gap-2 text-[11.5px]"
                      title={file}
                    >
                      <input
                        type="checkbox"
                        checked={selected.has(file)}
                        disabled={closed || state === "busy"}
                        onChange={() => toggle(file)}
                      />
                      <FileText className="h-3 w-3 shrink-0 text-ink/45" />
                      <span className="truncate">{baseName(file)}</span>
                      {canBeSample(file) && (
                        <SampleToggle
                          active={samplePath === file}
                          disabled={closed || state === "busy"}
                          onClick={() =>
                            setSample(samplePath === file ? null : { kind: "path", path: file })
                          }
                        />
                      )}
                    </label>
                  ))}
                </div>
              </div>
            );
          })}
          {proposal.doubtful.length > 0 && (
            <div className="rounded-lg border border-dashed border-ink/15 p-2">
              <div className="text-[11.5px] text-ink/60">
                {tm("Maybe related, not selected (add them if the task needs them)")}
              </div>
              <div className="mt-1 max-h-32 space-y-0.5 overflow-y-auto pl-6">
                {proposal.doubtful.map((file) => (
                  <label key={file} className="flex items-center gap-2 text-[11.5px]" title={file}>
                    <input
                      type="checkbox"
                      checked={selected.has(file)}
                      disabled={closed || state === "busy"}
                      onChange={() => toggle(file)}
                    />
                    <FileText className="h-3 w-3 shrink-0 text-ink/45" />
                    <span className="truncate">{baseName(file)}</span>
                  </label>
                ))}
              </div>
            </div>
          )}
          {proposal.leftOut > 0 && (
            <div className="text-[11px] text-ink/55">
              {tm("{n} more matching files were left out (at most {max} are proposed).")
                .replace("{n}", String(proposal.leftOut))
                .replace("{max}", String(proposal.maxFiles ?? 0))}
            </div>
          )}
          {coverage && overLimit && run && (
            <LimitChoice
              coverage={coverage}
              count={counted}
              run={run}
              onRun={setChosenRun}
              types={types}
              onTypes={setTypes}
              subfolders={coverage.subfolders}
              onSubfolder={(folder) =>
                setSelected(new Set(proposal.files.filter((f) => f.startsWith(folder + "/"))))
              }
              drive={ctx.drive}
              disabled={closed || state === "busy"}
            />
          )}
          {coverage && !overLimit && types.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 text-[11px] text-ink/60">
              {tm("Only these file types are read: {types}.").replace(
                "{types}",
                types.map(typeLabel).join(", "),
              )}
              <button
                type="button"
                className={BUTTON}
                onClick={() => setTypes([])}
                disabled={closed || state === "busy"}
              >
                {tm("Every file type")}
              </button>
            </div>
          )}
          <div className="space-y-1">
            <div className="text-[11px] font-medium text-ink/60">
              {params.length ? tm("From the request:") : tm("Parameters")}
            </div>
            <ParamsEditor
              rows={params}
              onChange={setParams}
              disabled={closed || state === "busy"}
            />
          </div>
          <SampleOptions
            drive={ctx.drive}
            drives={ctx.drives}
            sample={sample}
            onSample={setSample}
            withReport={withReport}
            onWithReport={setWithReport}
            suggestion={guess && guess.path !== declined ? guess : null}
            onDismissSuggestion={() => setDeclined(guess?.path ?? null)}
            disabled={closed || state === "busy"}
            dataMissing={dataMissing}
          />
        </div>
      )}

      {error && <div className={NOTE_ERROR}>{error}</div>}

      {state === "started" ? (
        <div className="flex items-center gap-1.5 text-[12px] text-emerald-800 dark:text-emerald-200">
          <Check className="h-3.5 w-3.5" />
          {tm("Started as a task.")}
        </div>
      ) : state === "dismissed" ? (
        <div className="text-[12px] text-ink/55">{tm("Dismissed.")}</div>
      ) : expired ? (
        <div className="text-[12px] text-ink/55">{tm("This proposal has expired.")}</div>
      ) : (
        <div className="flex flex-wrap gap-2">
          {!empty && (
            <>
              <PrimaryButton
                onClick={() => void start()}
                disabled={state === "busy" || selected.size === 0 || dataMissing || counted === 0}
              >
                {state === "busy" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                {tm("Start the task")}
              </PrimaryButton>
              <RunAndScheduleButton
                proposalId={proposal.proposalId}
                drive={ctx.drive}
                sample={!!sample}
                disabled={state === "busy" || selected.size === 0 || dataMissing || counted === 0}
                error={error}
                onRun={start}
              />
            </>
          )}
          <button
            type="button"
            onClick={() => void dismiss()}
            disabled={state === "busy"}
            className={BUTTON}
          >
            {tm("Dismiss")}
          </button>
        </div>
      )}
    </div>
  );
}

/** Under a chat answer that may be a task (R-M3): offer to run it as one. A
 *  task's offer has its proposal ready, started with one click; an unsure one
 *  asks the box for the proposal first. */
export function OfficeOffer({
  query,
  offer,
  sample,
}: {
  query: string;
  offer: OfficeOfferInfo;
  /** The sample the chat answer was written on (E32 S6): the task follows it. */
  sample?: string;
}) {
  const { tm, lang } = useLang();
  const ctx = useOffice();
  const [state, setState] = useState<"idle" | "busy" | "open" | "started" | "dismissed" | "done">(
    "idle",
  );
  const [error, setError] = useState("");
  const proposal = offer.proposal;
  if (!ctx.enabled || !query || state === "done" || state === "dismissed") return null;
  if (state === "open" && proposal) return <ProposalCard proposal={proposal} sample={sample} />;
  const expired = !!proposal && proposal.expires !== null && Date.now() / 1000 > proposal.expires;

  async function propose() {
    setState("busy");
    try {
      const res = await suggestOfficeTask({
        query,
        force: true,
        lang,
        drive: ctx.drive || undefined,
        drives: ctx.drives,
        conversationId: ctx.conversationId ?? undefined,
      });
      if (res.proposal) ctx.onProposal(res.proposal, sample);
      else toast.error(tm("The box did not make a proposal for this request."));
      setState("done");
    } catch (err) {
      if (isPurposeError(err)) ctx.onPurpose();
      toast.error(officeErrorText(err, tm, ctx.drive));
      setState("idle");
    }
  }

  async function start(ready: OfficeProposal, repeat?: OfficeScheduleChoice): Promise<boolean> {
    const { folders, files } = proposalPick(ready, new Set(ready.files));
    setState("busy");
    setError("");
    try {
      const sub = await startOfficeProposal({
        proposalId: ready.proposalId,
        folders,
        files,
        params: paramsDict(ready.params.map((p) => ({ name: p.name, value: p.value }))),
        lang,
        drive: ctx.drive || undefined,
        drives: ctx.drives,
        profile: ctx.profile,
        sample: sample ? { path: sample } : undefined,
        schedule: repeat,
      });
      setState("started");
      announceProposalSchedule(sub, tm);
      ctx.onStarted(sub, ready.query || query);
      return true;
    } catch (err) {
      if (isPurposeError(err)) ctx.onPurpose();
      setError(officeErrorText(err, tm, ctx.drive));
      setState("idle");
      return false;
    }
  }

  async function dismiss(ready: OfficeProposal) {
    setState("busy");
    setError("");
    try {
      await dismissOfficeProposal(ready.proposalId, ctx.drive || undefined);
      setState("dismissed");
    } catch (err) {
      setError(officeErrorText(err, tm, ctx.drive));
      setState("idle");
    }
  }

  const busy = state === "busy";
  const names = proposal ? proposal.files.map(baseName) : [];
  // R-K3: over the file limit the user chooses first (batches, the first files,
  // a narrower selection), on the card.
  const limit = proposal?.coverage;
  const overLimit = !!limit && !limit.inventory && limit.over;
  return (
    <div className="mt-2 space-y-1.5 rounded-lg border border-ink/10 bg-ink/[0.03] px-2.5 py-1.5 text-[12px]">
      <div className="flex flex-wrap items-center gap-2">
        <Briefcase className="h-3.5 w-3.5 shrink-0" style={{ color: ACCENT_TEXT }} />
        <span className="min-w-0 flex-1 text-ink/70">
          {offer.text || tm("Shall I run this as a task over whole files?")}
        </span>
        {state === "started" ? (
          <span className="flex items-center gap-1.5 text-emerald-800 dark:text-emerald-200">
            <Check className="h-3.5 w-3.5" />
            {tm("Started as a task.")}
          </span>
        ) : !proposal ? (
          <button type="button" onClick={() => void propose()} disabled={busy} className={BUTTON}>
            {busy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            {tm("Run as a task")}
          </button>
        ) : expired ? (
          <span className="text-ink/55">{tm("This proposal has expired.")}</span>
        ) : (
          <>
            {names.length > 0 && !overLimit ? (
              <>
                <PrimaryButton onClick={() => void start(proposal)} disabled={busy}>
                  {busy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  {tm("Start the task")}
                </PrimaryButton>
                <RunAndScheduleButton
                  proposalId={proposal.proposalId}
                  drive={ctx.drive}
                  sample={!!sample}
                  disabled={busy}
                  error={error}
                  onRun={(choice) => start(proposal, choice)}
                />
              </>
            ) : names.length > 0 ? null : (
              <button
                type="button"
                onClick={() => ctx.openWorkPack(query)}
                disabled={busy}
                className={BUTTON}
              >
                <FolderOpen className="h-3.5 w-3.5" />
                {tm("Choose folders and files")}
              </button>
            )}
            {names.length > 0 && (
              <button
                type="button"
                onClick={() => setState("open")}
                disabled={busy}
                className={BUTTON}
              >
                {tm("Show the files")}
              </button>
            )}
            <button
              type="button"
              onClick={() => void dismiss(proposal)}
              disabled={busy}
              className={BUTTON}
            >
              {tm("Dismiss")}
            </button>
          </>
        )}
      </div>
      {proposal && names.length > 0 && state !== "started" && !expired && (
        <div className="truncate pl-5 text-[11px] text-ink/55" title={names.join(", ")}>
          {tm("{n} files").replace("{n}", String(names.length))}: {names.slice(0, 3).join(", ")}
          {names.length > 3 ? ", …" : ""}
        </div>
      )}
      {limit && overLimit && state !== "started" && !expired && (
        <div className={`${NOTE_AMBER} ml-5`}>
          {tm(
            "This selection has {n} files; one run of a task reads at most {max}. Show the files to choose how it runs.",
          )
            .replace("{n}", String(limit.files))
            .replace("{max}", String(limit.maxFiles))}
        </div>
      )}
      {sample && state !== "started" && !expired && (
        <div className="truncate pl-5 text-[11px] text-ink/55" title={sample}>
          {tm("The result follows the sample {name}.").replace("{name}", pathName(sample))}
        </div>
      )}
      {error && <div className={NOTE_ERROR}>{error}</div>}
    </div>
  );
}

export type ProposalNoteInfo =
  | { state: "started"; jobId: string; query: string }
  | { state: "expired" };

/** E59: what became of a proposal under a reopened conversation's answer. */
export function ProposalNote({ note }: { note: ProposalNoteInfo }) {
  const { tm } = useLang();
  const ctx = useOffice();
  if (!ctx.enabled) return null;
  if (note.state === "expired") {
    return <div className="mt-2 text-[12px] text-ink/55">{tm("This proposal has expired.")}</div>;
  }
  return (
    <div className="mt-2 flex flex-wrap items-center gap-2 text-[12px]">
      <span className="flex items-center gap-1.5 text-emerald-800 dark:text-emerald-200">
        <Check className="h-3.5 w-3.5" />
        {tm("Started as a task.")}
      </span>
      {note.jobId && (
        <button type="button" onClick={() => ctx.openTask(note.jobId)} className={BUTTON}>
          {tm("Open the task")}
          <ChevronRight className="h-3.5 w-3.5" />
        </button>
      )}
    </div>
  );
}
