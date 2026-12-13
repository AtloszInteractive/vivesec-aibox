import { z } from "zod";

// UI data layer over the ViVeSec AIBox adapter's agentic UI channel
// (spec §2.4: /api/v1/ui/ask + /api/v1/ui/poll bounded long-poll).
//
// These are plain async functions, not server functions: the embedded UI is
// served from ViVeSec's resource server and reaches the AIBox through their
// tunnel, which only forwards the versioned /api/v1/... contract. A framework
// route like /_serverFn/<build-hash> would pin every UI build to one exact
// AIBox build and break their fallback-to-latest scheme.
//
// The { data } call shape is kept so callers read the same either way.

import {
  adapterAsk,
  adapterCancelJob,
  adapterChildren,
  adapterCreateConversation,
  adapterDeleteConversation,
  adapterDeleteJob,
  adapterDemoConfig,
  adapterGetConversation,
  adapterConversationsPage,
  adapterRenameConversation,
  adapterSession,
  adapterDownloadGenerated,
  adapterDriveFile,
  adapterDriveFilePreview,
  adapterDriveFiles,
  adapterFeedback,
  adapterFollowJob,
  adapterFolderChildren,
  adapterGeneratedFiles,
  adapterGetJob,
  adapterInsight,
  adapterJobsPage,
  adapterListJobs,
  adapterMarkJobSeen,
  adapterSave,
  adapterScope,
  adapterChooseActiveDrive,
  adapterSaveSearchChoice,
  adapterCompanyView,
  adapterCompanyLogo,
  adapterGetUserProfile,
  adapterSaveUserProfile,
  adapterSnoozeProfileReminder,
  adapterSpeak,
  adapterStatus,
  adapterSubmitJob,
  adapterTaskAnswer,
  adapterTaskApprove,
  adapterTaskDismiss,
  adapterTaskGet,
  adapterTaskProposal,
  adapterTaskRefine,
  adapterTaskSave,
  adapterTaskPreview,
  adapterTaskStart,
  adapterTaskSubmit,
  adapterTaskSuggest,
  adapterScheduleCreate,
  adapterScheduleChange,
  adapterScheduleDelete,
  adapterScheduleList,
  adapterSchedulePreview,
  adapterScheduleRun,
  adapterScheduleUpdate,
  adapterTemplateLibrary,
  adapterStarters,
  adapterTranscribe,
  AdapterError,
  AdapterJobContinuesError,
  defaultDrive as adapterDefaultDrive,
  driveRoot,
  type AdapterAction,
  type AdapterCompanyFact,
  type AdapterCompanyView,
  type AdapterSearchChoice,
  type AdapterUserProfile,
  type AdapterUserProfileState,
  type AdapterAnswer,
  type AdapterConversation,
  type AdapterConversationSummary,
  type AdapterConversationTurn,
  type AdapterInvestigation,
  type AdapterSuggestion,
  type AdapterJobStatus,
  type AdapterJobSummary,
  type AdapterTasksElsewhere,
  type AdapterTaskEstimate,
  type AdapterJobProgress,
  type AdapterVoice,
  type AdapterApp,
  type ChatProfile,
  type ChatPolicy,
  type OfficeOffer,
  type OfficeProposal,
  type OfficeRunChoice,
  type OfficeSaveResult,
  type OfficeSchedule,
  type OfficeScheduleChoice,
  type OfficeScheduleList,
  type OfficeSchedulePreview,
  type OfficeSchedulePreviewRun,
  type OfficeScheduleRule,
  type ScheduleExtras,
  type ScheduleDay,
  type ScheduleEnd,
  type OfficeTaskSubmission,
  type OfficeTaskView,
  type TaskSample,
  type DocumentPreview,
} from "../rag/adapter-client";
import type { BoxVersion } from "../build-info";
import type { BoxShutdown } from "../rag/box-shutdown";

export type {
  ChatProfile,
  ChatPolicy,
  AdapterJobProgress,
  AdapterTaskEstimate,
  AdapterInvestigation,
  AdapterSuggestion,
  ChatStarter,
  ChatStarters as ChatStartersInfo,
  DocQuestion,
  OfficeCoverage,
  OfficeOffer,
  OfficeProposal,
  OfficeProposalGroup,
  OfficeRunChoice,
  OfficeSaveResult,
  OfficeSchedule,
  OfficeScheduleChoice,
  OfficeScheduleList,
  OfficeSchedulePreview,
  OfficeSchedulePreviewRun,
  OfficeScheduleRule,
  OfficeScheduleRun,
  ScheduleExtras,
  ScheduleNotify,
  ScheduleDay,
  ScheduleEnd,
  OfficeTaskParam,
  OfficeTaskQuestion,
  OfficeTaskSave,
  OfficeTaskStep,
  OfficeTaskSubmission,
  OfficeTaskView,
  OfficeTemplateResult,
  LibraryTemplate,
  SuggestedSample,
  TaskSample,
  TemplateNotice,
  DocumentPreview,
  DocumentPreviewTable,
} from "../rag/adapter-client";
export { AdapterError };

const ACTIONS = [
  "search",
  "summary",
  "report",
  "tracking",
  "presentation",
  "memo",
  "analyze",
] as const;

// The UI sends i18n codes (en/hu/da/de); the adapter's generator expects a
// language NAME (matches adapter/llm.py _REFUSALS). Unknown -> let the adapter
// default (English) by sending undefined.
const LANG_NAME: Record<string, string> = {
  en: "English",
  hu: "Hungarian",
  da: "Danish",
  de: "German",
};
function langName(code?: string): string | undefined {
  if (!code) return undefined;
  return LANG_NAME[code.toLowerCase()] ?? undefined;
}

function baseName(path?: string | null): string {
  if (!path) return "document";
  const trimmed = path.replace(/\/+$/, "");
  const idx = trimmed.lastIndexOf("/");
  return idx >= 0 ? trimmed.slice(idx + 1) || trimmed : trimmed;
}

/** A citation's label: the file name; a structured record (E29: a log or ODIN
 *  entry, `<folder>/~records/<source>/<title> (<hash>)`) shows its title only. */
function sourceLabel(path?: string | null): string {
  const name = baseName(path);
  return path?.includes("/~records/") ? name.replace(/ \([0-9a-f]{12}\)$/, "") : name;
}

export type RagCitation = {
  rank: number;
  source: string;
  fileId?: string;
  chunk: number;
  score: number;
  label: string;
  snippet: string;
  /** Recognised (OCR) text and its quality, 0-100. */
  ocrQuality?: number;
  /** A passage of a secondary source (presentation, summary, guide, description). */
  sourceKind?: string;
  /** "company-profile": the approved company fields (E32 S7), not a file;
   *  "user-profile": the asking user's own profile (test 8, X19). */
  origin?: string;
};

export type RagAskResult = {
  ok: boolean;
  profile?: ChatProfile;
  auditId?: string;
  answer: string;
  mode: string;
  backend: string;
  command?: string;
  label?: string;
  /** The quick action the adapter actually ran (echoed back), if any. */
  action?: string;
  /** Filename-mode (#search files:) result list. */
  files?: { path: string; mtime: number | null; size: number | null }[];
  sources: string[];
  citations: RagCitation[];
  confidence?: { score: number; band: "green" | "amber" | "red"; auditId?: string };
  refused?: boolean;
  /** The analyst planner asked back instead of answering. */
  clarify?: boolean;
  /** Investigation tables the answer was built on (XLSX export). */
  investigations?: AdapterInvestigation[];
  /** Proactive chat: next questions and evidence observations. */
  suggestions?: AdapterSuggestion[];
  observations?: string[];
  /** E30 A8b: the message was taken as a task (a proposal turn). */
  officeProposal?: OfficeProposal;
  /** E30 A8b: the message may be a task; the UI offers to run it as one. */
  officeOffer?: OfficeOffer;
  /** E59: a reopened conversation's proposal that is no longer pending. */
  proposalNote?: { state: "started"; jobId: string; query: string } | { state: "expired" };
  /** E32 S6: the answer was written on this sample (a drive path). */
  sample?: string;
  error?: string;
  backgroundJobId?: string;
};

export type RagHealth = {
  ok: boolean;
  ollama_running?: boolean;
  llm_available?: boolean;
  gen_model?: string;
  embed_model?: string;
  embed_backend?: string;
  index_ready?: boolean;
  mode?: string;
  /** On-box speech engines; absent/false means the box has no voice backend. */
  voice?: AdapterVoice;
  app?: AdapterApp;
  chatPolicy?: ChatPolicy;
  version?: BoxVersion | null;
  shutdown?: BoxShutdown | null;
  error?: string;
};

export async function ragHealth(): Promise<RagHealth> {
  try {
    const status = await adapterStatus();
    if (!status.ok) {
      return { ok: false, error: status.error ?? "adapter unreachable" };
    }
    return {
      ok: true,
      ollama_running: status.uiReady,
      llm_available: status.uiReady,
      index_ready: status.fsReady,
      embed_backend: status.features.join(", ") || "basic",
      voice: status.voice,
      app: status.app,
      chatPolicy: status.chatPolicy,
      version: status.version ?? null,
      shutdown: status.shutdown ?? null,
      mode: status.uiReady
        ? "aibox-adapter (/api/v1/ui)"
        : status.locked
          ? "locked"
          : "adapter-not-ready",
    };
  } catch (err) {
    return { ok: false, error: err instanceof Error ? err.message : "adapter unreachable" };
  }
}

const askInput = z.object({
  query: z.string().min(1),
  profile: z.enum(["grounded", "hybrid"]).optional(),
  lang: z.string().optional(),
  drive: z.string().optional(),
  // Quick actions (function specification v2 F1-F7). The UI's slash command
  // maps to one of these; the adapter then runs the structured task instead
  // of a plain grounded question.
  action: z.enum(ACTIONS).optional(),
  mode: z.enum(["files", "text"]).optional(),
  audience: z.string().optional(),
  purpose: z.string().optional(),
  // Remaining quick-action dialog answers ("Quick-action function upgrade").
  coverage: z.string().optional(),
  report_type: z.string().optional(),
  aspect: z.string().optional(),
  keywords: z.string().optional(),
  outcome: z.string().optional(),
  situation: z.string().optional(),
  extra: z.string().optional(),
  // Source files picked in the F1/F3/F5 dialog (adapter-side filter).
  files: z.array(z.string()).optional(),
  // Search scope selection. Narrows the drives the box already granted; the
  // adapter refuses anything wider with a 403.
  drives: z.array(z.string()).optional(),
  // Persistent thread (F1); omitted = the default thread, i.e. the pre-thread
  // behaviour. Unknown ids answer 404.
  conversationId: z.string().optional(),
  // E30 R-M3: the switch at the chat input (office agent only).
  officeMode: z.enum(["chat", "task"]).optional(),
  // false: no task recognition (the chat answer after a dismissed proposal).
  suggest: z.boolean().optional(),
});

export async function askRag({
  data,
  onProgress,
  onSubmitted,
  untilDone,
}: {
  data: z.input<typeof askInput>;
  onProgress?: (progress: AdapterJobProgress) => void;
  /** The box accepted the question as this job (it can be stopped from now). */
  onSubmitted?: (jobId: string) => void;
  /** Wait for the answer however long it takes (a chat question). */
  untilDone?: boolean;
}): Promise<RagAskResult> {
  const empty: RagAskResult = {
    ok: false,
    answer: "",
    mode: "",
    backend: "",
    sources: [],
    citations: [],
  };
  try {
    const result = await adapterAsk(
      {
        query: data.query,
        profile: data.profile,
        lang: langName(data.lang),
        drive: data.drive,
        action: data.action as AdapterAction | undefined,
        mode: data.mode,
        audience: data.audience,
        purpose: data.purpose,
        coverage: data.coverage,
        report_type: data.report_type,
        aspect: data.aspect,
        keywords: data.keywords,
        outcome: data.outcome,
        situation: data.situation,
        extra: data.extra,
        files: data.files,
        drives: data.drives,
        conversationId: data.conversationId,
        officeMode: data.officeMode,
        suggest: data.suggest,
        topK: data.action ? undefined : 5,
      },
      onProgress,
      { onSubmitted, untilDone },
    );

    return ragResultFromAdapter(result);
  } catch (err) {
    if (err instanceof AdapterJobContinuesError) {
      return { ...empty, backgroundJobId: err.jobId };
    }
    return { ...empty, error: err instanceof Error ? err.message : "bridge error" };
  }
}

function ragResultFromAdapter(result: AdapterAnswer): RagAskResult {
  const empty: RagAskResult = {
    ok: false,
    answer: "",
    mode: "",
    backend: "",
    sources: [],
    citations: [],
  };
  if (!result.ok) return { ...empty, error: result.error ?? "adapter error" };
  const citations: RagCitation[] = result.citations.map((c) => ({
    rank: c.ref,
    source: c.path ?? c.chunk_id ?? c.origin ?? "document",
    fileId: c.path ?? undefined,
    chunk: typeof c.page_number === "number" ? c.page_number : 0,
    score: Math.round((c.score ?? 0) * 100),
    label: c.origin ? (c.title ?? "") : sourceLabel(c.path),
    snippet: c.snippet,
    ...(c.origin ? { origin: c.origin } : {}),
    ...(typeof c.ocr_quality === "number" ? { ocrQuality: c.ocr_quality } : {}),
    ...(c.source_kind ? { sourceKind: c.source_kind } : {}),
  }));
  const sources = Array.from(new Set(citations.map((c) => c.label)));
  const answer = result.answer?.trim() ? result.answer : (result.hits[0]?.snippet ?? "");
  const refused = !answer;
  return {
    ok: true,
    answer,
    mode: refused ? "refused" : "aibox",
    backend: result.backend ?? "aibox-adapter",
    label: result.corpus_id,
    action: result.action ?? undefined,
    profile: result.profile,
    auditId: result.audit_id ?? result.confidence?.audit_id,
    files: result.files,
    sources,
    citations,
    confidence: result.confidence
      ? {
          score: result.confidence.score,
          band: result.confidence.band,
          auditId: result.confidence.audit_id,
        }
      : undefined,
    refused,
    clarify: result.clarify,
    investigations: result.investigations,
    suggestions: result.suggestions,
    observations: result.observations,
    officeProposal: result.officeProposal,
    officeOffer: result.officeOffer,
    sample: result.sample,
  };
}

export type BackgroundJob = AdapterJobSummary;

function adapterInput(data: z.input<typeof askInput>) {
  return {
    query: data.query,
    profile: data.profile,
    lang: langName(data.lang),
    drive: data.drive,
    action: data.action as AdapterAction | undefined,
    mode: data.mode,
    audience: data.audience,
    purpose: data.purpose,
    coverage: data.coverage,
    report_type: data.report_type,
    aspect: data.aspect,
    keywords: data.keywords,
    outcome: data.outcome,
    situation: data.situation,
    extra: data.extra,
    files: data.files,
    drives: data.drives,
    conversationId: data.conversationId,
    topK: data.action ? undefined : 5,
  };
}

export async function submitRagJob({ data }: { data: z.input<typeof askInput> }) {
  return adapterSubmitJob({ ...adapterInput(data), origin: "background" });
}

export type TasksElsewhere = AdapterTasksElsewhere;

/** The task list, and the drives that hold the caller's other tasks (R-K10);
 *  null when the box has no job store. */
export function listRagJobs(
  drive?: string,
  caseRef?: string,
): Promise<{ jobs: BackgroundJob[]; elsewhere: TasksElsewhere } | null> {
  return adapterJobsPage({ drive }, "background", caseRef);
}

/** The caller's chat questions on the box (running ones are followed again
 *  after a reload); null when the box has no job store. */
export function listChatJobs(drive?: string): Promise<BackgroundJob[] | null> {
  return adapterListJobs({ drive }, "chat");
}

/** Waits for a chat question that is already running on the box. */
export async function followRagJob(
  jobId: string,
  drive?: string,
  onProgress?: (progress: AdapterJobProgress) => void,
): Promise<RagAskResult> {
  try {
    return ragResultFromAdapter(await adapterFollowJob(jobId, { drive }, onProgress));
  } catch (err) {
    return {
      ok: false,
      answer: "",
      mode: "",
      backend: "",
      sources: [],
      citations: [],
      error: err instanceof Error ? err.message : "bridge error",
    };
  }
}

export async function getRagJob(jobId: string, drive?: string): Promise<{
  job: BackgroundJob;
  result?: RagAskResult;
}> {
  const restored = await adapterGetJob(jobId, { drive });
  return {
    job: restored.summary,
    result: restored.answer ? ragResultFromAdapter(restored.answer) : undefined,
  };
}

export async function markRagJobSeen(jobId: string, drive?: string): Promise<void> {
  await adapterMarkJobSeen(jobId, { drive });
}

export async function cancelRagJob(jobId: string, drive?: string): Promise<Record<string, unknown>> {
  return adapterCancelJob(jobId, { drive });
}

export async function deleteRagJob(jobId: string, drive?: string): Promise<void> {
  await adapterDeleteJob(jobId, { drive });
}

export type { AdapterJobStatus };

// ---------------------------------------------------------------------------
// E30 office agent (A8 tasks, A8b proposals). Failures are thrown as the
// AdapterError of the box (status, code, message): the UI words them.
// ---------------------------------------------------------------------------

export function submitOfficeTask(input: {
  query: string;
  folders: string[];
  files: string[];
  params?: Record<string, string>;
  lang?: string;
  drive?: string;
  /** The search scope (R-K5): narrows the drives the box grants. */
  drives?: string[];
  conversationId?: string;
  profile?: ChatProfile;
  /** E32: the file or library template the output follows; the own report next to it. */
  sample?: TaskSample;
  withReport?: boolean;
  /** R-K3: how a selection over the file limit runs, and the file types it keeps. */
  run?: OfficeRunChoice["run"];
  types?: string[];
}): Promise<OfficeTaskSubmission> {
  return adapterTaskSubmit({ ...input, lang: langName(input.lang) });
}

export function getOfficeTask(jobId: string, drive?: string): Promise<OfficeTaskView> {
  return adapterTaskGet(jobId, { drive });
}

export function answerOfficeTask(
  jobId: string,
  answers: Record<string, string>,
  drive?: string,
  added?: { folders: string[]; files: string[] },
): Promise<OfficeTaskSubmission> {
  return adapterTaskAnswer(jobId, answers, { drive }, added);
}

export function refineOfficeTask(input: {
  jobId: string;
  query: string;
  lang?: string;
  drive?: string;
  profile?: ChatProfile;
  /** undefined keeps the task's sample, null drops it, else names another. */
  sample?: TaskSample | null;
  withReport?: boolean;
}): Promise<OfficeTaskSubmission> {
  return adapterTaskRefine({ ...input, lang: langName(input.lang) });
}

export function approveOfficeTask(jobId: string, drive?: string) {
  return adapterTaskApprove(jobId, { drive });
}

export function saveOfficeTask(
  jobId: string,
  format: "docx" | "xlsx" | "pptx" | "pdf" | undefined,
  drive?: string,
  utcOffset?: number,
  output?: "template" | "report",
): Promise<OfficeSaveResult> {
  return adapterTaskSave(jobId, format, { drive }, utcOffset, output);
}

/** The slide pictures of a task's deck before it is saved. */
export function previewOfficeTask(
  jobId: string,
  output: "template" | "report" | undefined,
  drive?: string,
  utcOffset?: number,
) {
  return adapterTaskPreview(jobId, output, { drive }, utcOffset);
}

/** The library templates the caller may choose as the sample of a task. */
export function listTemplateLibrary(drive?: string, drives?: string[]) {
  return adapterTemplateLibrary({ drive, drives });
}

/** E33: the relationship view's name and a fresh chat's typical questions, from
 *  the box's domain profile in the screen language (a code: "hu"). */
export function listChatStarters(lang: string, drive?: string, drives?: string[]) {
  return adapterStarters({ lang, drive, drives });
}

export function suggestOfficeTask(input: {
  query: string;
  lang?: string;
  drive?: string;
  /** The search scope (R-K5): narrows the drives the box grants. */
  drives?: string[];
  conversationId?: string;
  force?: boolean;
}) {
  return adapterTaskSuggest({ ...input, lang: langName(input.lang) });
}

export function getOfficeProposal(proposalId: string, drive?: string) {
  return adapterTaskProposal(proposalId, { drive });
}

export function startOfficeProposal(input: {
  proposalId: string;
  folders: string[];
  files: string[];
  params?: Record<string, string>;
  lang?: string;
  drive?: string;
  /** The search scope (R-K5): narrows the drives the box grants. */
  drives?: string[];
  profile?: ChatProfile;
  sample?: TaskSample;
  withReport?: boolean;
  run?: OfficeRunChoice["run"];
  types?: string[];
  /** F2 "Run and schedule": on when the first result is approved. */
  schedule?: OfficeScheduleChoice;
}): Promise<OfficeTaskSubmission> {
  return adapterTaskStart({ ...input, lang: langName(input.lang) });
}

export function dismissOfficeProposal(proposalId: string, drive?: string): Promise<void> {
  return adapterTaskDismiss(proposalId, { drive });
}

// F2 (R-M12): schedules of approved tasks. Every call is a POST with a JSON body
// (the tile's frame socket drops a GET's query string).
export function createOfficeSchedule(
  input: ScheduleExtras & {
    jobId: string;
    recurrence: OfficeScheduleRule;
    output?: "template" | "report";
    format?: string;
    target?: string;
    drive?: string;
  },
): Promise<OfficeSchedule> {
  return adapterScheduleCreate(input);
}

export function listOfficeSchedules(drive?: string): Promise<OfficeScheduleList> {
  return adapterScheduleList({ drive });
}

export function setOfficeScheduleState(
  scheduleId: string,
  state: "active" | "paused",
  drive?: string,
): Promise<OfficeSchedule> {
  return adapterScheduleUpdate(scheduleId, state, { drive });
}

export function deleteOfficeSchedule(scheduleId: string, drive?: string): Promise<void> {
  return adapterScheduleDelete(scheduleId, { drive });
}

export function changeOfficeSchedule(
  scheduleId: string,
  changes: Partial<OfficeScheduleChoice>,
  drive?: string,
): Promise<OfficeSchedule> {
  return adapterScheduleChange(scheduleId, changes, { drive });
}

export function runOfficeScheduleNow(scheduleId: string, drive?: string) {
  return adapterScheduleRun(scheduleId, { drive });
}

export function previewOfficeSchedule(input: {
  jobId?: string;
  scheduleId?: string;
  proposalId?: string;
  recurrence?: OfficeScheduleRule;
  nameTemplate?: string;
  format?: string;
  drive?: string;
}): Promise<OfficeSchedulePreview> {
  return adapterSchedulePreview(input);
}

// ---------------------------------------------------------------------------
// F1 — Persistent conversation threads. Scoped to (user, drive, profile) on
// the box; the UI only ever sees its own. `null` from the list call means the
// box predates threads, and the UI keeps the single default conversation.
// ---------------------------------------------------------------------------

export type ConversationSummary = AdapterConversationSummary;
export type Conversation = AdapterConversation;
export type ConversationTurn = AdapterConversationTurn;

// Search scope selection a new thread is started with (create only).
type ConversationScope = { drive?: string; profile?: ChatProfile; drives?: string[] };

/** The threads, and how many stay hidden here because they were built over
 *  drives this scope does not cover (R-K10). */
export function listConversations(
  scope: ConversationScope,
): Promise<{ conversations: ConversationSummary[]; hidden: number } | null> {
  return adapterConversationsPage(scope);
}

export function createConversation(scope: ConversationScope, title?: string): Promise<Conversation> {
  return adapterCreateConversation(scope, title);
}

export function getConversation(id: string, scope: ConversationScope): Promise<Conversation | null> {
  return adapterGetConversation(id, scope);
}

export function renameConversation(id: string, title: string, scope: ConversationScope): Promise<void> {
  return adapterRenameConversation(id, title, scope);
}

export function deleteConversation(id: string, scope: ConversationScope): Promise<void> {
  return adapterDeleteConversation(id, scope);
}

/** A stored assistant turn rendered as an answer card. The history is kept
 *  footer-free and without the confidence block, so a restored card carries
 *  the text and the cited sources only — never a recomputed score. A question
 *  back keeps its options as buttons only while it is the thread's last turn
 *  (`pending`): the box reads the next message as the reply to that one only. */
export function conversationTurnResult(turn: ConversationTurn, pending = false): RagAskResult {
  const citations: RagCitation[] = (turn.sources ?? [])
    .filter((source) => source.source_path || source.chunk_id)
    .map((source, index) => ({
      rank: index + 1,
      source: source.source_path ?? source.chunk_id ?? "document",
      fileId: source.source_path ?? undefined,
      chunk: 0,
      score: 0,
      label: sourceLabel(source.source_path),
      snippet: "",
    }));
  return {
    ok: true,
    answer: turn.content,
    mode: "aibox",
    backend: "conversation",
    sources: Array.from(new Set(citations.map((c) => c.label))),
    citations,
    refused: !turn.content.trim(),
    ...(pending && turn.clarify ? { clarify: true } : {}),
    ...proposalOfTurn(turn),
  };
}

/** E59: a stored task proposal on a reopened turn. Pending: the card (the turn
 *  is the proposal) or the offer under the answer comes back with its buttons;
 *  otherwise a note says what became of it. The start runs on the box's own
 *  checks, as for a live proposal. */
function proposalOfTurn(turn: ConversationTurn): Partial<RagAskResult> {
  const state = turn.proposalState;
  if (!state) return {};
  if (state.state === "pending") {
    return turn.proposal_kind === "card"
      ? { officeProposal: state.proposal }
      : { officeOffer: { kind: "task", proposal: state.proposal } };
  }
  return { proposalNote: state };
}

// ---------------------------------------------------------------------------
// C7 — Save steps: persist a generated answer to the ViVeSecBox drive over the
// adapter's ws-fs channel (B6). When the box rejects the write (permission) or
// no channel is connected, the file stays in the AIBox session store and the
// UI offers a download instead.
// ---------------------------------------------------------------------------

export type SaveFormat = "md" | "txt" | "pdf" | "docx" | "pptx" | "xlsx";

export type SaveResult = {
  ok: boolean;
  transferred: boolean;
  name: string;
  path?: string;
  format?: string;
  size?: number;
  reason?: string;
  canDownload: boolean;
  drive?: string;
  drive_name?: string;
  error?: string;
};

const saveInput = z.object({
  name: z.string().min(1),
  text: z.string().min(1),
  format: z.enum(["md", "txt", "pdf", "docx", "pptx", "xlsx"]).optional(),
  title: z.string().optional(),
  drive: z.string().optional(),
  lang: z.string().max(16).optional(),
  kind: z.literal("answer").optional(),
  sources: z
    .array(
      z.object({
        rank: z.number().int().positive(),
        label: z.string(),
        where: z.string().optional(),
        page: z.number().int().nonnegative().optional(),
      }),
    )
    .optional(),
});

export async function saveToDrive({
  data,
}: {
  data: z.input<typeof saveInput>;
}): Promise<SaveResult> {
  try {
    const res = await adapterSave({
      name: data.name,
      text: data.text,
      format: data.format,
      title: data.title,
      drive: data.drive,
      lang: data.lang,
      kind: data.kind,
      sources: data.sources,
    });
    return {
      ok: res.ok,
      transferred: res.transferred,
      name: res.name,
      path: res.path,
      format: res.format,
      size: res.size,
      reason: res.reason,
      canDownload: Boolean(res.download),
      drive: res.drive,
      drive_name: res.drive_name,
      error: res.error,
    };
  } catch (err) {
    return {
      ok: false,
      transferred: false,
      name: data.name,
      canDownload: false,
      error: err instanceof Error ? err.message : "save failed",
    };
  }
}

export type GeneratedFile = { name: string; size: number; mtime: number };

// ---------------------------------------------------------------------------
// Answer feedback — one rating per displayed answer. The adapter stores the
// rating joined with the full answer trace (audit id = join key) as JSONL on
// the box; rated exchanges become gold-set candidates for the customer corpus.
// ---------------------------------------------------------------------------

const feedbackInput = z.object({
  auditId: z.string().min(1),
  rating: z.enum(["up", "down"]),
  reason: z.string().optional(),
  comment: z.string().optional(),
  question: z.string().optional(),
  answer: z.string().optional(),
  drive: z.string().optional(),
});

export async function sendFeedback({
  data,
}: {
  data: z.input<typeof feedbackInput>;
}): Promise<{ ok: boolean; error?: string }> {
  try {
    const res = await adapterFeedback({
      auditId: data.auditId,
      rating: data.rating,
      reason: data.reason,
      comment: data.comment,
      question: data.question,
      answer: data.answer,
      drive: data.drive,
    });
    return { ok: res.ok, error: res.error };
  } catch (err) {
    return { ok: false, error: err instanceof Error ? err.message : "feedback failed" };
  }
}

/** Files still held in the AIBox session store: everything the box has not
 *  taken over the ws-fs channel (permission denied / box offline). */
export async function listGeneratedFiles({
  data,
}: {
  data: { drive?: string };
}): Promise<{ ok: boolean; files: GeneratedFile[]; error?: string }> {
  try {
    return { ok: true, files: await adapterGeneratedFiles({ drive: data.drive }) };
  } catch (err) {
    return { ok: false, files: [], error: err instanceof Error ? err.message : "listing failed" };
  }
}

// ---------------------------------------------------------------------------
// Drives — the ViVeSecBox drive is the hard ACL boundary (one drive = one
// corpus). In production the drive comes from the box session; the picker below
// exists only so the demo/test build can switch between the drives on the box.
// ---------------------------------------------------------------------------

export type DriveInfo = { name: string; path: string };
export type DriveList = {
  ok: boolean;
  drives: DriveInfo[];
  current: string;
  picker: boolean;
  /** The ViVeSecBox named no drive (not opened from a room with a drive) and none is granted: nothing can be searched. */
  noDrive?: boolean;
  error?: string;
};

export type ScopeDrive = { path: string; name: string; active: boolean };
export type SearchChoice = AdapterSearchChoice;
export type ScopeInfo = {
  ok: boolean;
  activeDrive: string;
  drives: ScopeDrive[];
  /** The box named no drive: the user may pick the active one (R-K5). */
  choosable: boolean;
  /** Where the box found the drives (box-probe: only drives with a synced file). */
  source: string;
  /** The user's "Search in" choice kept on the box (null: none); undefined
   *  when the box does not keep it (an older adapter). */
  search?: SearchChoice | null;
  /** AC9: name prefixes the search leaves out (drive-scope `isExcludedPath`). */
  excludeMarkers: string[];
};

/** The drives this session may search. Server-resolved: the entitlement never
 *  reaches the browser, so a selection can only ever narrow this list. */
export async function listScope(drive?: string): Promise<ScopeInfo> {
  try {
    const scope = await adapterScope({ drive });
    return {
      ok: scope.ok,
      activeDrive: scope.activeDrive,
      drives: scope.drives,
      choosable: scope.choosable,
      source: scope.source,
      search: scope.search,
      excludeMarkers: scope.excludeMarkers,
    };
  } catch {
    return {
      ok: false,
      activeDrive: drive ?? "",
      drives: [],
      choosable: false,
      source: "",
      excludeMarkers: [],
    };
  }
}

/** Keeps the user's "Search in" choice on the box (R-A2). */
export function saveSearchChoice(choice: SearchChoice, drive?: string) {
  return adapterSaveSearchChoice({ choice, drive });
}

export type CompanyView = AdapterCompanyView;
export type CompanyFact = AdapterCompanyFact;

/** The company profile as the caller may read it (R-A2), and its logo. */
export function readCompanyView(): Promise<CompanyView> {
  return adapterCompanyView();
}

export function readCompanyLogo(): Promise<string | null> {
  return adapterCompanyLogo();
}

/** The user's pick of the active drive (R-K5); "" goes back to the box's default.
 *  Returns the active drive the box now uses. */
export async function chooseActiveDrive(choice: string, drive?: string): Promise<string> {
  return (await adapterChooseActiveDrive({ choice, drive })).activeDrive;
}

export type UserProfile = AdapterUserProfile;
export type UserProfileState = AdapterUserProfileState;

/** The caller's own profile (F1); the box decides whose it is. */
export function getMyProfile(): Promise<UserProfileState> {
  return adapterGetUserProfile();
}

/** Saves the caller's own profile on the revision it was read at. */
export function saveMyProfile(profile: UserProfile, base: number): Promise<UserProfileState> {
  return adapterSaveUserProfile(profile, base);
}

/** "Later" of the profile reminder: the box keeps it quiet for this user for a while. */
export function snoozeProfileReminder(): Promise<UserProfileState> {
  return adapterSnoozeProfileReminder();
}

export async function listDrives(): Promise<DriveList> {
  // Embedded there is no demo-config endpoint, so the picker stays off and the
  // drive comes from the ViVeSecBox session.
  const cfg = await adapterDemoConfig();
  const pinned = cfg?.drive || adapterDefaultDrive();
  const session = pinned ? null : await adapterSession();
  const current = pinned || session?.drive || "";
  const picker = cfg?.picker ?? false;
  if (cfg?.drives) {
    // Standalone box: the rooms come from the user's identity token.
    const drives = cfg.drives
      .map((path) => ({ name: path.split("/").filter(Boolean).pop() ?? path, path }))
      .sort((a, b) => a.name.localeCompare(b.name));
    return { ok: true, drives, current, picker };
  }
  if (!picker) {
    return {
      ok: true,
      drives: [],
      current,
      picker: false,
      noDrive: session?.driveSelected === false,
    };
  }
  try {
    const children = await adapterChildren(cfg?.driveRoot ?? driveRoot());
    const drives = children
      .filter((c) => !c.file)
      .map((c) => ({ name: c.path.split("/").filter(Boolean).pop() ?? c.path, path: `${c.path}/` }))
      .sort((a, b) => a.name.localeCompare(b.name));
    return { ok: true, drives, current, picker: true };
  } catch (err) {
    return {
      ok: false,
      drives: [],
      current,
      picker: true,
      error: err instanceof Error ? err.message : "drive listing failed",
    };
  }
}

/** Signed-in identity from the ViVeSecBox session; empty when not embedded. */
export async function sessionUser(): Promise<string> {
  return (await adapterSession()).user;
}

export type DriveFileInfo = {
  path: string;
  name: string;
  size: number | null;
  mtime: number | null;
};
export type DriveEntryInfo = DriveFileInfo & { file: boolean };

/** Reject anything outside the drive early. The adapter checks the scope and
 *  the file/folder ACL itself (/ui/files/children); this only saves a call. */
function withinDrive(path: string, drive: string): boolean {
  const root = drive.replace(/\/+$/, "");
  const p = path.replace(/\/+$/, "");
  if (p.includes("..") || !p.startsWith("/")) return false;
  return p === root || p.startsWith(root + "/");
}

/** One folder. `drive` is the active drive the request is made from; `root`
 *  the granted drive being browsed (R-K5 3/3), the active one by default.
 *  Browsing another drive never changes the active one. */
export async function listDriveChildren({
  data,
}: {
  data: { drive?: string; root?: string; path?: string };
}): Promise<{ ok: boolean; entries: DriveEntryInfo[]; error?: string }> {
  const drive = data.drive ?? adapterDefaultDrive();
  const root = data.root || drive;
  const path = (data.path || root).replace(/\/+$/, "");
  if (!withinDrive(path, root)) {
    return { ok: false, entries: [], error: "path outside the drive" };
  }
  try {
    const entries = await adapterFolderChildren(drive, path);
    return {
      ok: true,
      entries: entries.map((e) => ({
        path: e.path,
        name: e.path.split("/").pop() ?? e.path,
        size: e.size,
        mtime: e.mtime,
        file: Boolean(e.file),
      })),
    };
  } catch (err) {
    return { ok: false, entries: [], error: err instanceof Error ? err.message : "listing failed" };
  }
}

export async function listDriveFiles({
  data,
}: {
  /** `drives` narrows the search to these granted drives; none = every one. */
  data: { drive?: string; pattern?: string; drives?: string[] };
}): Promise<{ ok: boolean; files: DriveFileInfo[]; truncated: boolean; error?: string }> {
  try {
    const res = await adapterDriveFiles(
      data.drive ?? adapterDefaultDrive(),
      data.pattern ?? "",
      data.drives,
    );
    return {
      ok: true,
      truncated: res.truncated,
      files: res.entries
        .filter((e) => e.file)
        .map((e) => ({
          path: e.path,
          name: e.path.split("/").pop() ?? e.path,
          size: e.size,
          mtime: e.mtime,
        })),
    };
  } catch (err) {
    return {
      ok: false,
      files: [],
      truncated: false,
      error: err instanceof Error ? err.message : "file listing failed",
    };
  }
}

// ---------------------------------------------------------------------------
// Corporate Data Insight (/data): platform telemetry aggregated on the box.
// Only values the box actually reports are filled in — everything else stays
// null and the card says so, rather than showing a plausible-looking number.
// ---------------------------------------------------------------------------

export type InsightValue = number | string | null;

export type PlatformInsight = {
  ok: boolean;
  error?: string;
  /** ViVeSecBox side: what the drive sync has handed over. */
  box: {
    drives: InsightValue;
    files: InsightValue;
    folders: InsightValue;
    dataSizeBytes: InsightValue;
    storageMode: InsightValue;
    wsFsConnected: boolean | null;
    users: InsightValue;
    messages: InsightValue;
    lastBackupTime: InsightValue;
    lastBackupSize: InsightValue;
    perDrive: { name: string; files: number; bytes: number }[];
    types: { ext: string; files: number; bytes: number }[];
  };
  /** AI Box side: index + runtime. */
  ai: {
    documents: InsightValue;
    pages: InsightValue;
    chunks: InsightValue;
    corpora: InsightValue;
    activeSessions: InsightValue;
    generatedFiles: InsightValue;
    features: InsightValue;
    watchdogSeconds: InsightValue;
    llmModel: InsightValue;
    tokensPerSec: InsightValue;
    gpuPartitions: InsightValue;
    powerWatts: InsightValue;
    totalRequests: InsightValue;
  };
};

export async function platformInsight(): Promise<PlatformInsight> {
  const empty: PlatformInsight = {
    ok: false,
    box: {
      drives: null,
      files: null,
      folders: null,
      dataSizeBytes: null,
      storageMode: null,
      wsFsConnected: null,
      users: null,
      messages: null,
      lastBackupTime: null,
      lastBackupSize: null,
      perDrive: [],
      types: [],
    },
    ai: {
      documents: null,
      pages: null,
      chunks: null,
      corpora: null,
      activeSessions: null,
      generatedFiles: null,
      features: null,
      watchdogSeconds: null,
      llmModel: null,
      tokensPerSec: null,
      gpuPartitions: null,
      powerWatts: null,
      totalRequests: null,
    },
  };
  try {
    // The caller's own view (E03): counts cover only drives, folders and files
    // this user may see. No model is involved and no content is read.
    const st = await adapterInsight(adapterDefaultDrive());
    const idx = st.index ?? {};
    const drives = st.drives ?? [];
    return {
      ok: true,
      box: {
        drives: drives.length || null,
        files: st.files ?? null,
        folders: st.folders ?? null,
        dataSizeBytes: st.bytes || null,
        storageMode: st.storage_mode ?? null,
        wsFsConnected: st.ws_fs?.connected ?? null,
        // Not reported by the box today — the card must say so.
        users: null,
        messages: null,
        lastBackupTime: null,
        lastBackupSize: null,
        perDrive: drives
          .map((d) => ({ name: d.name, files: d.files, bytes: d.bytes }))
          .sort((a, b) => b.files - a.files),
        types: (st.types ?? []).map((t) => ({ ext: t.ext, files: t.files, bytes: t.bytes })),
      },
      ai: {
        documents: idx.documents ?? null,
        pages: idx.pages ?? null,
        chunks: idx.chunks ?? null,
        corpora: drives.length || null,
        activeSessions: st.sessions?.active ?? null,
        generatedFiles: st.generated_files ?? null,
        features: st.features?.length ? st.features.join(", ") : null,
        watchdogSeconds: st.watchdog_seconds ?? null,
        // No telemetry endpoint for these yet.
        llmModel: null,
        tokensPerSec: null,
        gpuPartitions: null,
        powerWatts: null,
        totalRequests: null,
      },
    };
  } catch (err) {
    return { ...empty, error: err instanceof Error ? err.message : "insight failed" };
  }
}

export async function downloadGenerated({
  data,
}: {
  data: { name: string; drive?: string };
}): Promise<{
  ok: boolean;
  name: string;
  contentB64?: string;
  contentType?: string;
  error?: string;
}> {
  try {
    return await adapterDownloadGenerated({ name: data.name, drive: data.drive });
  } catch (err) {
    return {
      ok: false,
      name: data.name,
      error: err instanceof Error ? err.message : "download failed",
    };
  }
}

export type DriveDocument = {
  ok: boolean;
  blob?: Blob;
  contentType?: string;
  error?: string;
};

/** How long the viewer waits for a file saved a moment ago (still in the scan). */
const SCANNING_WAIT_MS = 30_000;
const SCANNING_RETRY_MS = 1_500;

/** Fetch one drive document in full, straight from the ViVeSecBox.
 *  Used by the viewer: the AI Box never stored the file itself. A room the box
 *  holds answers `scanning` while a just-saved file is still being checked. */
export async function openDriveDocument(path: string, drive?: string): Promise<DriveDocument> {
  const deadline = Date.now() + SCANNING_WAIT_MS;
  try {
    for (;;) {
      const res = await adapterDriveFile({ path, drive });
      if (res.ok || res.error !== "scanning" || Date.now() >= deadline) return res;
      await new Promise((resolve) => setTimeout(resolve, SCANNING_RETRY_MS));
    }
  } catch (err) {
    return { ok: false, error: err instanceof Error ? err.message : "the box did not answer" };
  }
}

/** An office document's text and tables for the viewer (a simplified view). */
export async function previewDriveDocument(path: string, drive?: string): Promise<DocumentPreview> {
  const deadline = Date.now() + SCANNING_WAIT_MS;
  try {
    for (;;) {
      const res = await adapterDriveFilePreview({ path, drive });
      if (res.ok || res.error !== "scanning" || Date.now() >= deadline) return res;
      await new Promise((resolve) => setTimeout(resolve, SCANNING_RETRY_MS));
    }
  } catch (err) {
    return { ok: false, error: err instanceof Error ? err.message : "the box did not answer" };
  }
}

/* ------------------------------- Voice I/O ------------------------------- */
export type TranscriptResult = { ok: boolean; text: string; error?: string };

/** Recorded utterance -> text, transcribed on the box. The text is then sent
 *  through askRag unchanged, so a spoken question is grounded and cited the
 *  same way a typed one is. */
export async function transcribeSpeech({
  data,
}: {
  data: { audio: Blob; lang?: string; drive?: string };
}): Promise<TranscriptResult> {
  try {
    return await adapterTranscribe({
      audio: data.audio,
      lang: langName(data.lang),
      drive: data.drive,
    });
  } catch (err) {
    return { ok: false, text: "", error: err instanceof Error ? err.message : "stt failed" };
  }
}

export type SpeechResult = { ok: boolean; audio?: Blob; truncated?: boolean; error?: string };

/** Answer text -> audio, synthesised on the box. */
export async function synthesizeSpeech({
  data,
}: {
  data: { text: string; lang?: string; drive?: string };
}): Promise<SpeechResult> {
  try {
    return await adapterSpeak({ text: data.text, lang: langName(data.lang), drive: data.drive });
  } catch (err) {
    return { ok: false, error: err instanceof Error ? err.message : "tts failed" };
  }
}
