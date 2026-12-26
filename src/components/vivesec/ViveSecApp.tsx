import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
} from "react";
import { toast } from "sonner";
import { Toaster } from "@/components/ui/sonner";
import {
  askSystemNotice,
  canAskSystemNotice,
  claimNotice,
  isActiveJob,
  needsAttention,
  showSystemNotice,
  systemNoticeAllowed,
} from "./task-alerts";
import { ScheduleList } from "./OfficeSchedule";
import { MatrixScheduleButton } from "./MatrixSchedule";
import { scheduleOutcomeText, skipReasonText } from "./schedule-text";
import { motion, AnimatePresence } from "framer-motion";
import { LanguageProvider, useLang, LANGS, type Lang } from "./i18n";
import { DataInsightCard } from "./DataInsightCard";
import { getDataInsightCopy } from "./data-insight";
import { DriveExplorerModal } from "./DriveExplorerModal";
import {
  answerBlocks,
  citationParts,
  inlineSpans,
  optionValue,
  parseMemoTitle,
  parseReport,
  parseSlides,
  parseSummary,
  parseTracking,
  splitAuditFooter,
  speakableText,
  auditLines,
  SAMPLING_TERMS,
} from "./live-parse";
import {
  askRag,
  cancelRagJob,
  conversationTurnResult,
  createConversation,
  deleteConversation,
  deleteRagJob,
  followRagJob,
  getConversation,
  getRagJob,
  listChatJobs,
  listConversations,
  listDriveChildren,
  listDriveFiles,
  listDrives,
  listScope,
  saveSearchChoice,
  chooseActiveDrive,
  sessionUser,
  listGeneratedFiles,
  listRagJobs,
  markRagJobSeen,
  platformInsight,
  ragHealth,
  listChatStarters,
  renameConversation,
  saveToDrive,
  sendFeedback,
  submitRagJob,
  downloadGenerated,
  openDriveDocument,
  previewDriveDocument,
  type DocumentPreviewTable,
  submitOfficeTask,
  type OfficeCoverage,
  type OfficeOffer as OfficeOfferInfo,
  type OfficeProposal,
  type OfficeRunChoice,
  type OfficeTaskSubmission,
  type DriveInfo,
  type BackgroundJob,
  type ConversationSummary,
  type ConversationTurn,
  type GeneratedFile,
  type PlatformInsight,
  type SaveFormat,
  type ScopeDrive,
  type TasksElsewhere,
  type ChatProfile,
  type ChatPolicy,
  type AdapterJobProgress,
  type AdapterInvestigation,
  type AdapterSuggestion,
  type ChatStarter,
  type ChatStartersInfo,
  type DocQuestion,
} from "@/lib/api/rag.functions";
import {
  graphApi,
  type GraphInvestigationView,
  type GraphLabel,
  type GraphProfile,
  type GraphWatchCheck,
} from "@/lib/api/graph.functions";
import { UI_BUILD, versionDiffers, type BoxVersion } from "@/lib/build-info";
import {
  keepDraft,
  keepOpenJob,
  keptDraft,
  keptOpenJob,
  reloadKeepingDraft,
  useUiUpdateAvailable,
} from "@/lib/ui-update";
import {
  AdapterGraphError,
  adapterCaseList,
  adapterClientLog,
  isEmbedded,
  onCaseRefIssued,
  setRequestPurpose,
  storeInfo,
  purposeIncomplete,
  type AdapterCase,
  type AdapterPurposeConfig,
  type RequestPurpose,
  type SaveSource,
} from "@/lib/rag/adapter-client";
import {
  CHANNEL_LOST_TEXT,
  channelState,
  isChannelDown,
  noteChannel,
  onChannelState,
  setChannelReporter,
  takeChannelTrouble,
  type ChannelState,
} from "@/lib/rag/frame-channel";
import { setBoxShutdown, shutdownSourceText, type BoxShutdown } from "@/lib/rag/box-shutdown";
import { useVoice } from "./use-voice";
import { AccountMenu } from "./AccountMenu";
import { AppSwitcher } from "./AppSwitcher";
import { appKey, currentApp } from "@/lib/app-switch";
import { hasMarkdownTable, requestedFormat } from "@/lib/requested-format";
import { MatrixMark } from "./MatrixMark";
import { DocumentStoreModal } from "./DocumentStoreModal";
import { CaseDialog } from "./CaseDialog";
import { useIsAdmin } from "./useIsAdmin";
import {
  ArrowLeft,
  ArrowRight,
  MoreVertical,
  Send,
  Laptop,
  Search,
  RefreshCw,
  List,
  Lock,
  Sparkles,
  FileText,
  FileSpreadsheet,
  FileCode,
  FileBarChart,
  FileArchive,
  X,
  Check,
  Copy,
  ClipboardList,
  BarChart3,
  StickyNote,
  Search as SearchIcon,
  ChevronRight,
  CornerLeftUp,
  Folder,
  Zap,
  CircleDot,
  Bot,
  Workflow,
  Database,
  Mail,
  Presentation,
  ChevronLeft,
  ChevronDown,
  LayoutTemplate,
  Pencil,
  Link2,
  ShieldCheck,
  History,
  Eye,
  Lightbulb,
  CornerDownRight,
  CheckSquare,
  AlertTriangle,
  Scale,
  Users,
  Home,
  Save,
  Mic,
  Square,
  Volume2,
  VolumeX,
  Loader2,
  Download,
  ThumbsUp,
  ThumbsDown,
  MessageSquare,
  Trash2,
  Network,
  FileSearch,
  RotateCcw,
  FolderOpen,
  Briefcase,
  Building2,
  UserRound,
} from "lucide-react";
import { GraphPanel, type GraphSource } from "./GraphPanel";
import { pathName, sampleParam, type SampleChoice } from "./office-template";
import {
  EMPTY_PACK,
  OfficeOffer,
  OfficeProvider,
  OfficeTaskCard,
  OfficeTaskPanel,
  PackLimitPanel,
  ProposalCard,
  ProposalNote,
  type ProposalNoteInfo,
  WorkPackComposer,
  isPurposeError,
  officeErrorText,
  officePhaseText,
  officeOutcomeText,
  interruptedText,
  estimateText,
  officeJobLabel,
  packSize,
  paramsDict,
  refusedCoverage,
  saveReasonText,
  savedWhere,
  type OfficeContextValue,
  type ParamRow,
  type WorkPack,
  useOffice,
} from "./OfficeTask";
import { ACCENT, ACCENT_TEXT, DANGER_TEXT, inkA, inkText, ON_ACCENT } from "./brand";
import {
  DriveScopeProvider,
  DriveTag,
  ExcludedTag,
  isExcludedPath,
  useDriveLabel,
  type DriveScopeValue,
} from "./drive-scope";
import { asksForPresentation } from "./presentation-request";
import { ThemeLogo, ThemeMenuItems } from "./ThemeControls";
import { UserProfileDialog, UserProfileMenuItems, UserProfileNudge } from "./UserProfileDialog";
import { CompanyInfoDialog, CompanyInfoMenuItem } from "./CompanyInfoDialog";

/* ---------- Types ---------- */
// One command per function specification v2 quick action (F1-F7), plus /data.
type SlashCmd =
  | "/summary"
  | "/report"
  | "/tracking"
  | "/memo"
  | "/search"
  | "/presentation"
  | "/data";

type DriveFileType = "pdf" | "docx" | "xlsx" | "pptx" | "csv" | "md" | "txt" | "mail" | "archive";

type DriveFile = {
  /** The ViVeSecBox path — also the citation's fileId, so the two line up. */
  id: string;
  name: string;
  type: DriveFileType;
  size: string;
  modified: string;
  /** Folder inside the drive, shown as the file's location. */
  folder?: string;
  preview?: string[];
  pages?: FilePage[];
};

type FilePage = { num: number; heading?: string; paragraphs: string[] };

type ActionItem = { id: string; text: string; assignee: string; done: boolean };

type ReportTask = {
  id: string;
  title: string;
  owner: string;
  status: "On Track" | "Delayed" | "At Risk" | "Done";
};

type Citation = {
  rank?: number;
  fileId: string;
  page: number;
  label: string;
  snippet?: string;
  terms?: string[];
  score?: number;
  /** Recognised (OCR) text: its quality, 0-100. */
  ocrQuality?: number;
  /** A passage of a secondary source (presentation, summary, guide, description). */
  sourceKind?: string;
  /** "company-profile": the approved company fields (E32 S7), not a file;
   *  "user-profile": the asking user's own profile (test 8, X19). */
  origin?: string;
};

/** A file whose NAME matches the search term (spec F7 2.A), shown alongside
 *  the content answer (2.B) so one query covers both. */
type FileHit = { id: string; name: string; folder?: string; type: DriveFileType };

type SlideLayout = "title" | "bullets" | "chart" | "big-number" | "two-column" | "timeline" | "cta";
type SlideChart = { unit?: string; points: { label: string; value: number; display: string }[] };
type Slide = {
  id: string;
  layout: SlideLayout;
  title: string;
  subtitle?: string;
  bullets?: string[];
  chart?: SlideChart;
  bigNumber?: string;
  bigCaption?: string;
  left?: { title: string; body: string };
  right?: { title: string; body: string };
  milestones?: { phase: string; label: string; detail: string }[];
  cta?: string[];
  source?: Citation;
};

/* Every AI card is rendered from a real AI Box answer, so each carries the
   grounding evidence: the C6 confidence band, the audit footer lines, the
   verbatim answer (what gets saved to the drive) and the citations. */
type LiveMeta = {
  profile?: ChatProfile;
  confidence?: { score: number; band: "green" | "amber" | "red" };
  audit?: string[];
  raw?: string;
  citations?: Citation[];
  /** C6 audit id — the join key for the answer-rating feedback. */
  auditId?: string;
  /** The question that produced this card (feedback fallback echo). */
  question?: string;
  /** The drive the answer was scoped to (feedback routing on the demo build). */
  feedbackDrive?: string;
  /** Analyst investigation tables behind the answer (XLSX export). */
  investigations?: AdapterInvestigation[];
  /** Proactive chat: next questions offered under the answer. */
  suggestions?: AdapterSuggestion[];
  /** Proactive chat: what the box noticed about the evidence. */
  observations?: string[];
  /** E30 A8b: the box offers to run the question as an office task. */
  officeOffer?: OfficeOfferInfo;
  /** E59: a reopened conversation's proposal that was started or has expired. */
  proposalNote?: ProposalNoteInfo;
  /** E32 S6: the Office chat wrote this answer on this sample (a drive path). */
  sample?: string;
};

type Message =
  | { id: string; role: "system"; text: string }
  | { id: string; role: "user"; text: string; ts: string; name: string }
  | {
      id: string;
      role: "ai";
      ts: string;
      name: string;
      kind: "text";
      text: string;
      tone?: "normal" | "error";
      /** A whole-document analysis (E10a) that stopped: the file, to resume it. */
      retryAnalyze?: string;
    }
  | {
      id: string;
      role: "ai";
      ts: string;
      name: string;
      kind: "thinking";
      startedAt: number;
      stage?: AdapterJobProgress;
      /** The box job answering it: a chat question can be stopped. */
      jobId?: string;
      stopping?: boolean;
    }
  | ({
      id: string;
      role: "ai";
      ts: string;
      name: string;
      kind: "summary";
      title: string;
      bullets: string[];
      actions: ActionItem[];
      email: string;
      edited?: boolean;
    } & LiveMeta)
  | ({
      id: string;
      role: "ai";
      ts: string;
      name: string;
      kind: "report";
      title: string;
      tasks: ReportTask[];
      metrics: { label: string; value: string; tone: "good" | "warn" | "bad" }[];
      narrative?: string[];
    } & LiveMeta)
  | ({
      id: string;
      role: "ai";
      ts: string;
      name: string;
      kind: "memo";
      title: string;
      body: string;
      edited?: boolean;
    } & LiveMeta)
  | ({
      id: string;
      role: "ai";
      ts: string;
      name: string;
      kind: "search";
      query: string;
      answer: string;
      citations: Citation[];
      fileHits?: FileHit[];
      /** An ask-back: its "- option" lines become buttons in the conversation. */
      clarify?: boolean;
    } & LiveMeta)
  | ({
      id: string;
      role: "ai";
      ts: string;
      name: string;
      kind: "deck";
      title: string;
      slides: Slide[];
      exported?: boolean;
      edited?: boolean;
    } & LiveMeta)
  | { id: string; role: "ai"; ts: string; name: string; kind: "file"; fileId: string }
  /** E30: an office task started from the chat; its state lives in the box job. */
  | { id: string; role: "ai"; ts: string; name: string; kind: "office_task"; jobId: string }
  /** E30 A8b: the box proposed which files to work from. */
  | {
      id: string;
      role: "ai";
      ts: string;
      name: string;
      kind: "office_proposal";
      proposal: OfficeProposal;
      /** It stands instead of the answer (task mode): Dismiss asks for the answer. */
      answerOnDismiss?: boolean;
      /** The sample the chat answer was written on (E32 S6). */
      sample?: string;
    }
  | {
      id: string;
      role: "ai";
      ts: string;
      name: string;
      kind: "data";
      insight: PlatformInsight | null;
      error?: string;
    };

/* ---------- Column routing ----------
   Where an answer lands is decided by where it was STARTED, not by its shape:
   a question typed in the chat is answered in the chat, a quick action is a
   deliverable and runs entirely in the results column. */

const AGENTS: {
  id: string;
  name: string;
  icon: typeof Sparkles;
  desc: string;
  commands: SlashCmd[];
}[] = [
  {
    id: "operations",
    name: "Operations Assistant",
    icon: Workflow,
    desc: "Day-to-day operations & playbooks",
    commands: ["/summary", "/report", "/tracking", "/memo", "/search", "/presentation", "/data"],
  },
];

const SLASH_COMMANDS: { cmd: SlashCmd; label: string; desc: string; icon: typeof Sparkles }[] = [
  {
    cmd: "/summary",
    label: "/summary",
    desc: "Create meeting summary & follow-up",
    icon: ClipboardList,
  },
  { cmd: "/report", label: "/report", desc: "Generate weekly status report", icon: BarChart3 },
  {
    cmd: "/tracking",
    label: "/tracking",
    desc: "Project summary & task tracking",
    icon: CheckSquare,
  },
  { cmd: "/memo", label: "/memo", desc: "Draft a decision memo", icon: StickyNote },
  { cmd: "/search", label: "/search", desc: "Intelligent knowledge retrieval", icon: SearchIcon },
  {
    cmd: "/presentation",
    label: "/presentation",
    desc: "Draft a slide deck from a document",
    icon: Presentation,
  },
  {
    cmd: "/data",
    label: "/data",
    desc: "Corporate data insight & platform status",
    icon: Database,
  },
];

const PANEL = "var(--surface-4)";
const PANEL_HI = "var(--surface-5)";
const BG = "var(--surface-2)";

/** Staging delay before an assistant message appears (the "typing" beat). */
const AI_REPLY_DELAY_MS = 350;
// Finished jobs put back as result cards when the page loads: the recent ones only.
const HYDRATE_RECENT_DAYS = 7;
const HYDRATE_RECENT_MAX = 50;

/** The box's answer when no room is bound to the request, and what the user reads instead. */
const NO_ROOM_ERROR = /Missing VVS-Drive header/i;
const NO_ROOM_TEXT = "No rooms are assigned to you yet. Ask the administrator for access.";
/** The box's answer when the ViVeSecBox names no drive (the app was not opened
 * from one of its rooms that has a drive) and the caller is granted none. */
const NO_DRIVE_ERROR = /\bno_drive\b/;
const NO_DRIVE_TEXT =
  "No drive is available to you. Open the AI Box from a ViVeSecBox room that has a drive, or ask the administrator to give you access to one.";
/** AL1: the box's error codes of a failed answer, in words (the raw code otherwise). */
const BOX_ERROR_TEXTS: Record<string, string> = {
  internal_error:
    "The answer stopped on an internal error of the AI Box; the details are in its log.",
  "service unavailable":
    "The AI Box service did not answer; it may be restarting. Try again in a minute.",
};
/** Test 7, B4: no record rule of the domain profile admits the user (no group). */
const RECORDS_HIDDEN_TEXT =
  "You are in no group the protected records are shared with, so answers and searches leave them out. Ask an administrator to add you to a group.";

/** Image types the document viewer renders inline (adapter _INLINE_TYPES). */
const INLINE_IMAGE_TYPES = new Set(["image/png", "image/jpeg", "image/gif", "image/webp"]);
/** Characters of a text document rendered at once; the rest is announced. */
const TEXT_VIEW_LIMIT = 400_000;
/** Office documents the viewer shows as their text and tables (adapter PREVIEW_EXTENSIONS). */
const PREVIEW_EXTS = new Set([
  ".xlsx",
  ".xlsm",
  ".xls",
  ".ods",
  ".csv",
  ".tsv",
  ".docx",
  ".odt",
  ".rtf",
  ".pptx",
  ".ppt",
  ".odp",
]);
/** Table rows rendered at first, and added by each "Show more rows". */
const PREVIEW_ROW_STEP = 300;

function extensionOfName(name: string): string {
  const base = name.slice(name.lastIndexOf("/") + 1);
  const dot = base.lastIndexOf(".");
  return dot > 0 ? base.slice(dot).toLowerCase() : "";
}

/* ---------- Active drive ----------
   Cards deep in the tree (save buttons) need the drive that produced them; the
   drive is the ACL boundary, so it must travel with every adapter call. */
const DriveContext = createContext<{
  drive: string;
  /** R-Kö3: the open conversation's title (names a saved answer). */
  conversationTitle?: string;
  /** R-Kö3: show a file of the drive in the file panel. */
  reveal?: (path: string) => void;
}>({ drive: "" });
function useDrive() {
  return useContext(DriveContext);
}

/* Answer cards open the Relationships view on an investigation subgraph. */
const GraphOpenContext = createContext<(view: GraphInvestigationView) => void>(() => {});
/* Brings the task list into view (on a narrow tile it sits behind a pane switch). */
const TasksOpenContext = createContext<() => void>(() => {});

/* The box probe (adapter drive_probe.py) confirms a drive only by a synced
   file of it: an empty drive is not offered until it has one. */
const DRIVE_PROBE_HINT =
  "Only drives with at least one synced file are shown. A new or empty drive appears once a file on it has been synced.";

/* R-K5: the ViVeSecBox named no drive and the user may reach several. The user
   picks the active one (the box keeps it and accepts only a granted drive):
   files are saved there, the file panel lists it, the default search covers it. */
function ActiveDrivePicker({
  drives,
  active,
  busy,
  probed,
  onChoose,
}: {
  drives: ScopeDrive[];
  active: string;
  busy: boolean;
  /** The drives came from the box probe (DRIVE_PROBE_HINT). */
  probed: boolean;
  onChoose: (path: string) => void;
}) {
  const { tm } = useLang();
  const [open, setOpen] = useState(false);
  const current = drives.find((d) => d.path === active);
  return (
    <div className="relative min-w-0">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        disabled={busy}
        aria-expanded={open}
        aria-haspopup="menu"
        title={tm("Active drive: files are saved here and searched by default")}
        className="inline-flex max-w-[14rem] items-center gap-1.5 rounded-full border border-ink/10 bg-ink/5 px-3 py-1.5 text-xs text-ink/80 transition hover:bg-ink/10 disabled:opacity-60"
      >
        {busy ? (
          <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin" />
        ) : (
          <Laptop className="h-3.5 w-3.5 shrink-0" style={{ color: ACCENT_TEXT }} />
        )}
        <span className="truncate">{current?.name || tm("Choose a drive")}</span>
        <ChevronDown className="h-3 w-3 shrink-0 text-ink/50" />
      </button>
      {open && (
        <div
          role="menu"
          className="absolute right-0 top-full z-50 mt-1 w-64 overflow-hidden rounded-lg border border-ink/10 shadow-xl"
          style={{ backgroundColor: "var(--surface-3)" }}
        >
          <div className="border-b border-ink/5 px-3 py-1.5 text-[10px] uppercase tracking-wider text-ink/40">
            {tm("Active drive")}
          </div>
          {drives.map((d) => (
            <button
              key={d.path}
              type="button"
              role="menuitem"
              onClick={() => {
                setOpen(false);
                onChoose(d.path);
              }}
              title={d.path}
              className={`flex w-full items-center gap-2 px-3 py-2 text-left text-[13px] transition hover:bg-ink/10 ${d.path === active ? "text-ink" : "text-ink/70"}`}
            >
              <Laptop
                className="h-3.5 w-3.5 shrink-0"
                style={{ color: d.path === active ? ACCENT_TEXT : inkText(0.4) }}
              />
              <span className="flex-1 truncate">{d.name}</span>
              {d.path === active && (
                <Check className="h-3.5 w-3.5" style={{ color: ACCENT_TEXT }} />
              )}
            </button>
          ))}
          {probed && (
            <div className="border-t border-ink/5 px-3 py-2 text-[11px] leading-snug text-ink/55">
              {tm(DRIVE_PROBE_HINT)}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function AppContexts({
  drive,
  driveScope,
  openGraph,
  openTasks,
  office,
  conversationTitle,
  reveal,
  children,
}: {
  drive: string;
  driveScope: DriveScopeValue;
  openGraph: (view: GraphInvestigationView) => void;
  openTasks: () => void;
  office: OfficeContextValue;
  conversationTitle?: string;
  reveal: (path: string) => void;
  children: React.ReactNode;
}) {
  return (
    <DriveContext.Provider value={{ drive, conversationTitle, reveal }}>
      <DriveScopeProvider value={driveScope}>
        <GraphOpenContext.Provider value={openGraph}>
          <TasksOpenContext.Provider value={openTasks}>
            <OfficeProvider value={office}>{children}</OfficeProvider>
          </TasksOpenContext.Provider>
        </GraphOpenContext.Provider>
      </DriveScopeProvider>
    </DriveContext.Provider>
  );
}

/* ---------- Slash command -> AIBox quick action ----------
   The adapter (adapter/service.py parse_action) routes the spec quick actions
   F1-F7 from an explicit payload action or a typed "#action" prefix. The demo
   UI uses "/" commands, so the mapping has to be explicit. /data has no adapter
   counterpart — it reads platform telemetry, not the document corpus. */
type LiveAction =
  | "search"
  | "summary"
  | "report"
  | "tracking"
  | "presentation"
  | "memo"
  | "analyze";
const LIVE_ACTIONS: Record<string, LiveAction> = {
  "/search": "search",
  "/summary": "summary",
  "/report": "report",
  "/tracking": "tracking",
  "/memo": "memo",
  "/presentation": "presentation",
  // Not offered in the slash menu: it needs a document, so it is reached from
  // the preview pane's "Analyze with AI" button.
  "/analyze": "analyze",
};

/** Dialog answers collected before a quick-action run (spec "UX logic"). */
type LiveExtras = {
  audience?: string;
  purpose?: string;
  /** Source files picked in the drive dialog — the adapter filters on these. */
  files?: string[];
  extra?: string;
  situation?: string;
  coverage?: string;
  reportType?: string;
  aspect?: string;
  keywords?: string;
  outcome?: string;
  /** An action set by the UI itself (the citation "Full analysis" button), not typed. */
  action?: LiveAction;
  /** E30 R-M3: the office agent's chat/task switch at the input. */
  officeMode?: "chat" | "task";
  /** false: the box does not look at whether the message is a task. */
  suggest?: boolean;
};

/* ---------- Guided dialogs (spec F1/F3/F5 "UX logic") ----------
   The spec walks the user through audience / purpose / source files before the
   model runs. The answers are not decoration: audience+purpose travel to the
   generator as PARAMETERS, the picked files become the adapter's retrieval
   source filter. */
type WizardKind = "summary" | "presentation" | "memo" | "report" | "search";
type WizardStep =
  | "audience"
  | "purpose"
  | "sources"
  | "extra"
  | "situation"
  | "subject"
  | "coverage"
  | "reportType"
  | "aspect"
  | "keywords";

const WIZARD_STEPS: Record<WizardKind, WizardStep[]> = {
  summary: ["coverage", "purpose", "sources", "extra"],
  presentation: ["audience", "purpose", "sources", "extra"],
  memo: ["audience", "purpose", "sources", "extra", "situation"],
  report: ["reportType", "coverage", "aspect", "audience", "sources"],
  search: ["subject", "keywords"],
};

/** The "subject" question only makes sense when the user has not already
 *  typed what they are after: "/search Q2 revenue" has answered it. */
function stepsFor(kind: WizardKind, brief: string): WizardStep[] {
  const steps = WIZARD_STEPS[kind];
  return brief.trim() ? steps.filter((s) => s !== "subject") : steps;
}

const REPORT_TYPE_OPTIONS = [
  "Quick report — short, summarized, bullet points",
  "General report — detailed and descriptive",
];

const ASPECT_OPTIONS = [
  "General (no specific aspect)",
  "Marketing",
  "Sales",
  "Financial",
  "IT",
  "HR",
  "Business strategy",
];

/** Steps answered by picking one prebuilt option. */
const CHOICE_OPTIONS: Partial<Record<WizardStep, string[]>> = {
  reportType: REPORT_TYPE_OPTIONS,
  aspect: ASPECT_OPTIONS,
};

/** Steps answered by typing, with the hint shown in the input. */
const TEXT_PLACEHOLDER: Partial<Record<WizardStep, string>> = {
  audience: "e.g. the board of directors",
  situation: "Describe the decision to be made",
  subject: "Describe what you are looking for",
  coverage: "e.g. the Q2 results and the risks behind them",
  keywords: "e.g. budget, deadline, risk",
};

/** Spec 3.2 / 5.2: prebuilt purpose answers; "Else" opens a free-text field.
 *  A kind without options goes straight to the free-text field. */
const PURPOSE_OPTIONS: Partial<Record<WizardKind, string[]>> = {
  presentation: ["Project summary & review (general)", "Project pitch", "Board update"],
  memo: [
    "Situation analysis with 3 suggested solution scenarios",
    "Decision making support backed up by data",
    "Find new perspectives",
  ],
};

const WIZARD_NOUN: Record<WizardKind, string> = {
  summary: "meeting summary",
  presentation: "presentation",
  memo: "decision making memo",
  report: "report",
  search: "search",
};

const WIZARD_CMD: Record<WizardKind, SlashCmd> = {
  summary: "/summary",
  presentation: "/presentation",
  memo: "/memo",
  report: "/report",
  search: "/search",
};

const WIZARD_OF: Record<string, WizardKind> = {
  "/summary": "summary",
  "/presentation": "presentation",
  "/memo": "memo",
  "/report": "report",
  "/search": "search",
};

function wizardQuestion(kind: WizardKind, step: WizardStep): string {
  const noun = WIZARD_NOUN[kind];
  switch (step) {
    case "audience":
      return `Who is the audience of the ${noun}?`;
    case "purpose":
      return `What is the purpose of the ${noun}?`;
    case "sources":
      return `Select the file(s) to be used as source for the ${noun}.`;
    case "extra":
      return `Is there any other relevant file or information that could be important for getting the best result with the ${noun}?`;
    case "situation":
      return "Please describe the decision making situation.";
    case "subject":
      return kind === "search"
        ? "What are you searching for?"
        : `What would you like the ${noun} to be about?`;
    case "coverage":
      return `What should the ${noun} cover?`;
    case "reportType":
      return "What type of report do you want?";
    case "aspect":
      return "Select the aspect of the report.";
    case "keywords":
      return "What words or keywords should it focus on?";
  }
}

type WizardState = {
  kind: WizardKind;
  /** The free text typed after the command, kept for the final request. */
  brief: string;
  /** Which column the run was started from, so the answer lands there. */
  pane: "chat" | "results";
  stepIndex: number;
  audience: string;
  purpose: string;
  files: string[];
  extra: string;
  situation: string;
  subject: string;
  coverage: string;
  reportType: string;
  aspect: string;
  keywords: string;
};

/** Split "/report last week" into { cmd: "/report", rest: "last week" }. */
function splitCommand(v: string): { cmd: string | null; rest: string } {
  const trimmed = v.trim();
  if (!trimmed.startsWith("/")) return { cmd: null, rest: trimmed };
  const sp = trimmed.search(/\s/);
  if (sp < 0) return { cmd: trimmed.toLowerCase(), rest: "" };
  return { cmd: trimmed.slice(0, sp).toLowerCase(), rest: trimmed.slice(sp + 1).trim() };
}

/* ---------- Helpers ---------- */
const hhmm = (d: Date) =>
  `${d.getHours().toString().padStart(2, "0")}:${d.getMinutes().toString().padStart(2, "0")}`;
const nowTs = () => hhmm(new Date());
const uid = () => Math.random().toString(36).slice(2, 9);

const fileIcon = (t: DriveFile["type"]) => {
  switch (t) {
    case "pdf":
      return FileText;
    case "xlsx":
      return FileSpreadsheet;
    case "csv":
      return FileSpreadsheet;
    case "docx":
      return FileText;
    case "pptx":
      return Presentation;
    case "md":
      return FileCode;
    case "mail":
      return Mail;
    case "archive":
      return FileArchive;
    default:
      return FileBarChart;
  }
};
const fileTint = (t: DriveFile["type"]) => {
  switch (t) {
    case "pdf":
      return "text-rose-700 dark:text-rose-400 bg-rose-400/10";
    case "xlsx":
      return "text-emerald-700 dark:text-emerald-400 bg-emerald-400/10";
    case "csv":
      return "text-emerald-700 dark:text-emerald-400 bg-emerald-400/10";
    case "docx":
      return "text-sky-700 dark:text-sky-400 bg-sky-400/10";
    case "pptx":
      return "text-orange-700 dark:text-orange-400 bg-orange-400/10";
    case "md":
      return "text-violet-700 dark:text-violet-400 bg-violet-400/10";
    case "mail":
      return "text-indigo-700 dark:text-indigo-400 bg-indigo-400/10";
    case "archive":
      return "text-stone-700 dark:text-stone-300 bg-stone-400/10";
    default:
      return "text-amber-700 dark:text-amber-400 bg-amber-400/10";
  }
};

/* ---------- Real drive files (adapter metadata mirror) ---------- */

const FILE_TYPES: DriveFileType[] = ["pdf", "docx", "xlsx", "pptx", "csv", "md", "txt"];
// An Office template is shown as the document type it makes (E32), and so are
// the RTF and OpenDocument files; e-mails and ZIP archives have their own icon.
const TEMPLATE_TYPES: Record<string, DriveFileType> = {
  dotx: "docx",
  xltx: "xlsx",
  potx: "pptx",
  rtf: "docx",
  odt: "docx",
  ods: "xlsx",
  odp: "pptx",
  eml: "mail",
  msg: "mail",
  zip: "archive",
};

function fileTypeOf(name: string): DriveFileType {
  const ext = (name.split(".").pop() ?? "").toLowerCase();
  if (TEMPLATE_TYPES[ext]) return TEMPLATE_TYPES[ext];
  return (FILE_TYPES as string[]).includes(ext) ? (ext as DriveFileType) : "txt";
}

function humanSize(bytes: number | null): string {
  if (bytes == null) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** The box reports mtime in nanoseconds; tolerate s / ms / ns. */
function humanMtime(mtime: number | null): string {
  if (!mtime) return "—";
  let ms = mtime;
  while (ms > 4_102_444_800_000) ms = Math.floor(ms / 1000); // > year 2100 -> too fine-grained
  if (ms < 4_102_444_800) ms *= 1000; // seconds -> ms
  const d = new Date(ms);
  if (Number.isNaN(d.getTime())) return "—";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} · ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** The drive segment of a box-absolute path (`/storage/drives/<name>/...`). */
function driveNameOf(path?: string): string {
  const parts = (path ?? "").split("/").filter(Boolean);
  return parts[0] === "storage" && parts[1] === "drives" ? (parts[2] ?? "") : "";
}

/** Where an exported source is: its folder inside the drive, after the
 *  drive's label when the card shows one. */
function sourceWhere(path: string, drive: string): string | undefined {
  const parts = path.split("/").filter(Boolean);
  const inDrive = parts[0] === "storage" && parts[1] === "drives" ? parts.slice(3) : parts;
  const where = [drive, ...inDrive.slice(0, -1)].filter(Boolean).join("/");
  return where || undefined;
}

/* R-K5: where questions, suggestions and tasks search. "active" (the default)
   is the active drive alone, "all" every drive the box grants, "pick" the
   listed ones. R-A2: the box keeps the last choice per user (it follows the
   user to another browser); a box that does not keep it leaves it in the
   browser, per app, as before. */
type ScopeChoice = { mode: "active" | "all" | "pick"; drives: string[] };
const SCOPE_KEY = "vivesec_scope_v2";
// Before R-K5 an empty list here meant "every drive": that default is not kept.
const OLD_SCOPE_KEY = "vivesec_scope";

function readScopeChoice(): ScopeChoice {
  const fallback: ScopeChoice = { mode: "active", drives: [] };
  if (typeof window === "undefined") return fallback;
  const store = window.localStorage;
  const old = store.getItem(appKey(OLD_SCOPE_KEY));
  if (old !== null) {
    store.removeItem(appKey(OLD_SCOPE_KEY));
    let migrated = fallback;
    try {
      const parsed: unknown = JSON.parse(old);
      // A deliberate selection of drives is kept; the empty "all" is not.
      if (Array.isArray(parsed) && parsed.length) {
        migrated = { mode: "pick", drives: parsed.map(String) };
      }
    } catch {
      // unreadable: the default
    }
    store.setItem(appKey(SCOPE_KEY), JSON.stringify(migrated));
    return migrated;
  }
  try {
    const parsed = JSON.parse(store.getItem(appKey(SCOPE_KEY)) ?? "null") as Partial<ScopeChoice>;
    if (parsed?.mode === "all") return { mode: "all", drives: [] };
    if (parsed?.mode === "pick" && Array.isArray(parsed.drives) && parsed.drives.length) {
      return { mode: "pick", drives: parsed.drives.map(String) };
    }
  } catch {
    // unreadable: the default
  }
  return fallback;
}

/** The scope choice matching a drive list: [] is every drive, the active
 *  drive alone is the default, anything else a pick. */
function choiceOf(drives: string[], activeRoot: string): ScopeChoice {
  if (!drives.length) return { mode: "all", drives: [] };
  if (drives.length === 1 && drives[0] === activeRoot) return { mode: "active", drives: [] };
  return { mode: "pick", drives };
}

function saveScopeChoice(choice: ScopeChoice) {
  window.localStorage.setItem(appKey(SCOPE_KEY), JSON.stringify(choice));
}

/** R-A2: once the box keeps the choice per user, the browser's copy goes. */
function forgetLocalScopeChoice() {
  window.localStorage.removeItem(appKey(SCOPE_KEY));
}

/** R-K5 3/2: the drives a task on a work pack asks for. The pack may hold files
 *  of other granted drives: those join the search scope's drives, so the
 *  conversation's history still reaches the task; the box checks every one.
 *  Undefined (no narrowing) when the scope is every drive, as before. */
function packDrives(pack: WorkPack, selected: string[], roots: string[]) {
  if (!selected.length) return undefined;
  const out = [...selected];
  for (const path of [...pack.folders, ...pack.files]) {
    const root = roots.find((r) => path === r || path.startsWith(`${r}/`));
    if (root && !out.includes(root)) out.push(root);
  }
  return out;
}

/** A folder of the drive panel; at the common root of several browsed drives
 *  (R-K5 3/3) each drive is one, marked when it is the active drive. */
type BrowseFolder = { path: string; name: string; drive?: boolean; active?: boolean };

function toDriveFile(
  f: { path: string; name: string; size: number | null; mtime: number | null },
  driveRoot: string,
): DriveFile {
  const rel = f.path.startsWith(driveRoot) ? f.path.slice(driveRoot.length) : f.path;
  const folder = rel.includes("/") ? rel.slice(0, rel.lastIndexOf("/")) : "";
  return {
    id: f.path,
    name: f.name,
    type: fileTypeOf(f.name),
    size: humanSize(f.size),
    modified: humanMtime(f.mtime),
    folder,
  };
}

/* ---------- Live task status mapping ---------- */
/** Map the model's free-form status word onto the tracker chip states. */
function toTaskStatus(s: string): ReportTask["status"] {
  const v = (s || "").toLowerCase();
  if (/done|complete|achieved|closed/.test(v)) return "Done";
  if (/delayed|late|overdue|blocked/.test(v)) return "Delayed";
  if (/risk|attention|warning/.test(v)) return "At Risk";
  return "On Track";
}

/** Closes a header menu on Escape or a press outside it. No covering layer:
 *  the press that closes the menu also reaches the button it was meant for. */
function useDismiss(open: boolean, close: () => void, ref: React.RefObject<HTMLElement | null>) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") close();
    };
    const onPress = (e: PointerEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) close();
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onPress);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onPress);
    };
  }, [open, close, ref]);
}

/* =========================================================== */

export function ViveSecApp() {
  return (
    <LanguageProvider>
      <ViveSecAppInner />
      {/* The app's toasts (a finished task, a save, an error) were sent to nobody: no
          Toaster was mounted. One here serves every build (web, tile, Matrix, Office). */}
      <Toaster position="bottom-left" closeButton />
    </LanguageProvider>
  );
}

function ViveSecAppInner() {
  const { t, tm, lang, suggestLang } = useLang();
  /** AL1: a failed answer's error code in words; an unknown one as it came. */
  const boxErrorReason = (detail: string) =>
    BOX_ERROR_TEXTS[detail] ? tm(BOX_ERROR_TEXTS[detail]) : detail;
  const [messages, setMessages] = useState<Message[]>(() => [
    {
      id: "sys1",
      role: "system",
      text: "This is the beginning of 'ViVeSec AI'. All messages are protected by strong encryption.",
    },
  ]);
  const [files, setFiles] = useState<DriveFile[]>([]);
  const [folders, setFolders] = useState<BrowseFolder[]>([]);
  const [cwd, setCwd] = useState("");
  const [searchHits, setSearchHits] = useState<DriveFile[] | null>(null);
  const [searchTruncated, setSearchTruncated] = useState(false);
  const [filesLoading, setFilesLoading] = useState(false);
  const [filesError, setFilesError] = useState<string>("");
  const [input, setInput] = useState("");
  const [showSlash, setShowSlash] = useState(false);
  const [driveOpen, setDriveOpen] = useState(false);
  const [graphOpen, setGraphOpen] = useState(false);
  // The relationship analysis is a Matrix AI feature: the Office AI never offers
  // it, however it is reached (its tile, the web switcher, the Matrix tunnel).
  // The build constant decides the first render; the stored choice is only
  // known in the browser.
  const [officeApp, setOfficeApp] = useState(__AIBOX_BOOT_APP__ === "office");
  useEffect(() => {
    setOfficeApp(currentApp() === "office");
  }, []);
  // Mounted from its first opening on: switching to the chat only hides it, so
  // a search and its picture are still there when the user comes back.
  const [graphMounted, setGraphMounted] = useState(false);
  useEffect(() => {
    if (graphOpen) setGraphMounted(true);
  }, [graphOpen]);
  // An investigation subgraph the Relationships view opens on (BV 1.3 / 2.3);
  // the key remounts the view for each one.
  const [graphInitial, setGraphInitial] = useState<GraphInvestigationView | null>(null);
  const [graphKey, setGraphKey] = useState(0);
  const openInvestigationGraph = useCallback((view: GraphInvestigationView) => {
    setGraphInitial(view);
    setGraphKey((k) => k + 1);
    setGraphOpen(true);
  }, []);
  const [previewFile, setPreviewFile] = useState<DriveFile | null>(null);
  const [previewCitation, setPreviewCitation] = useState<Citation | null>(null);
  const [viewerMode, setViewerMode] = useState<"side" | "split">("side");
  const [viewerCitations, setViewerCitations] = useState<Citation[]>([]);
  const [viewerIndex, setViewerIndex] = useState(0);
  const [highlightedFileId, setHighlightedFileId] = useState<string | null>(null);
  const [driveSearch, setDriveSearch] = useState("");
  const [driveView, setDriveView] = useState<"grid" | "list">("list");
  const [activeAgent, setActiveAgent] = useState("operations");
  const [pickerOpen, setPickerOpen] = useState(false);
  const [explorerOpen, setExplorerOpen] = useState(false);
  const [agentMenuOpen, setAgentMenuOpen] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  const resultScrollRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  /** Put a question opening into the composer, the cursor at its end. */
  const putInComposer = useCallback((text: string) => {
    setInput(text);
    setTimeout(() => {
      const box = textareaRef.current;
      box?.focus();
      box?.setSelectionRange(text.length, text.length);
    }, 0);
  }, []);
  // Below lg the three columns cannot coexist, so chat and results take turns.
  const [mobilePane, setMobilePane] = useState<"chat" | "results">("chat");

  // On wide screens the drive is part of the workspace, not an overlay, so it
  // starts open; the document viewer then opens over it. Set after mount to
  // keep the server-rendered markup and the first client render identical.
  useEffect(() => {
    if (window.matchMedia("(min-width: 1024px)").matches) setDriveOpen(true);
  }, []);
  // Message ids that belong to the results column (quick-action runs).
  const [resultIds, setResultIds] = useState<ReadonlySet<string>>(() => new Set());
  const [pendingAction, setPendingAction] = useState<SlashCmd | null>(null);
  const [actionBrief, setActionBrief] = useState("");

  /* ---------- AI Box connection ----------
     Every answer is produced by the AI Box (adapter + local LLM); there is no
     offline/mock answer path. The connection state only decides whether the
     composer accepts input, so the user is never shown a fabricated answer. */
  const [boxState, setBoxState] = useState<"probing" | "online" | "offline">("probing");
  const [boxDetail, setBoxDetail] = useState<string>("");
  // The shutdown or restart the box's status reports (E70): the header and the refusals say so.
  const [boxShutdown, setBoxShutdownState] = useState<BoxShutdown | null>(null);
  // The ViVeSec frame socket's channel (34/5): "lost" offers a reload.
  const [channel, setChannel] = useState<ChannelState>(channelState);
  useEffect(() => onChannelState(setChannel), []);
  const channelLost = channel === "lost";
  const boxOk = boxState === "online" && !channelLost && !boxShutdown;
  // What a blocked composer or a refused action says: a lost channel is not the box's fault.
  const noAnswerText = channelLost
    ? tm(CHANNEL_LOST_TEXT)
    : tm("AI Box unreachable — no answer can be produced.");
  useEffect(() => {
    if (!isEmbedded()) return;
    // A drop on the last page goes to the box's log; then this page starts its own.
    const trouble = takeChannelTrouble();
    const nav = performance.getEntriesByType?.("navigation")[0] as
      | PerformanceNavigationTiming
      | undefined;
    noteChannel("start", { detail: `${currentApp()} ${nav?.type ?? ""}`.trim() });
    if (trouble) void adapterClientLog(currentApp(), trouble);
    // A single call that got no answer goes to the box's log at once (AK26).
    setChannelReporter((events) => void adapterClientLog(currentApp(), events));
    return () => setChannelReporter(null);
  }, []);
  // Release identity of the box (E01). undefined = not probed yet; null = the
  // adapter predates version reporting.
  const [boxVersion, setBoxVersion] = useState<BoxVersion | null | undefined>(undefined);
  const [liveBusy, setLiveBusy] = useState(false);
  const [chatPolicy, setChatPolicy] = useState<ChatPolicy>({
    policy: "locked_grounded", default_profile: "grounded", allow_switch: false,
  });
  const [chosenProfile, setChosenProfile] = useState<ChatProfile | null>(null);
  const chatProfile: ChatProfile = chatPolicy.allow_switch
    ? chosenProfile ?? chatPolicy.default_profile
    : chatPolicy.default_profile;
  const [messageProfiles, setMessageProfiles] = useState<Record<string, ChatProfile>>({});
  /* ---------- Conversation threads (F1) ----------
     A thread lives on the box, scoped to (user, drive, profile). `null` is a
     new conversation that is not saved yet: the box creates the thread with the
     first chat question, so every conversation lands in the list and an
     untouched "New conversation" leaves nothing behind. "default" is the
     pre-thread rolling conversation, still listed while it has content. A box
     without the endpoints keeps using that default thread for `null`. */
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  /** R-K10: the caller's threads built over drives this scope does not cover. */
  const [hiddenConversations, setHiddenConversations] = useState(0);
  const [conversationId, setConversationId] = useState<string | null>(null);
  /** The drive selection the open thread belongs to (the box refuses any other). */
  const [conversationDrives, setConversationDrives] = useState<string[]>([]);
  /** The thread being created for the first question, so a quick second
   *  question joins it instead of starting another one. */
  const pendingThreadRef = useRef<Promise<string | null> | null>(null);
  const [conversationsSupported, setConversationsSupported] = useState<boolean | null>(null);
  const [threadsOpen, setThreadsOpen] = useState(false);
  const threadsRef = useRef<HTMLDivElement>(null);
  const agentMenuRef = useRef<HTMLDivElement>(null);
  const closeThreads = useCallback(() => setThreadsOpen(false), []);
  const closeAgentMenu = useCallback(() => setAgentMenuOpen(false), []);
  useDismiss(threadsOpen, closeThreads, threadsRef);
  useDismiss(agentMenuOpen, closeAgentMenu, agentMenuRef);
  const [threadBusy, setThreadBusy] = useState(false);
  const [threadDialog, setThreadDialog] = useState<
    { mode: "rename" | "delete"; id: string; title: string } | null
  >(null);
  /** Which (profile, drive) the remembered thread was already restored for. */
  const restoredRef = useRef("");
  const [backgroundJobs, setBackgroundJobs] = useState<BackgroundJob[]>([]);
  /** R-K10: the caller's tasks kept under its other drives (listed there). */
  const [tasksElsewhere, setTasksElsewhere] = useState<TasksElsewhere>([]);
  // Non-null means the results column shows that one run instead of the list.
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);
  const openJobReadRef = useRef(false);
  const [jobFilter, setJobFilter] = useState<"all" | "active" | "new">("all");
  const [jobSearch, setJobSearch] = useState("");
  const [earlierJobsOpen, setEarlierJobsOpen] = useState(false);
  // Older tasks are listed in pages: the box keeps hundreds of them.
  const [earlierJobsShown, setEarlierJobsShown] = useState(30);
  // Deleting a result is irreversible, so the row asks once; a native confirm()
  // would belong to the embedding host and could not be localised.
  const [confirmDeleteJobId, setConfirmDeleteJobId] = useState<string | null>(null);
  const [jobsError, setJobsError] = useState("");
  const [jobsSupported, setJobsSupported] = useState<boolean | null>(null);
  const jobsSupportedRef = useRef<boolean | null>(null);
  const hydratedJobsRef = useRef(new Set<string>());
  /** Office tasks started from this tab, until the box's job list has them. */
  const startedTasksRef = useRef(new Map<string, BackgroundJob>());
  // Chat questions the user stopped: their end is not reported as a failure.
  const stoppedJobsRef = useRef(new Set<string>());
  const messagesRef = useRef(messages);
  messagesRef.current = messages;
  // Which speech engines this box actually has (adapter/voice.py); both off by
  // default, so a box without a voice backend looks exactly as it does today.
  const [voiceCaps, setVoiceCaps] = useState({ stt: false, tts: false });
  // Analyst boxes (ADAPTER_APP_MODE=analyst) offer chat + relationships only; the
  // drive browser and quick actions stay in the code but are not shown. The mode
  // is unknown until the box answers; until then, and while it cannot be
  // reached, the narrower layout is shown, so quick actions never flash up.
  const [appMode, setAppMode] = useState<"workspace" | "analyst" | null>(null);
  const analyst = appMode !== "workspace";
  // E30: the office agent is shown only when the box reports it on
  // (workspace mode, ADAPTER_OFFICE_AGENT=on); the Matrix app never sees it.
  const [officeAgent, setOfficeAgent] = useState(false);
  const officeOn = officeAgent && !analyst;
  // With the office agent on, work goes through the chat and its work pack: the
  // F1-F7 quick actions (launcher, slash menu, "/" commands) stay in the code
  // but are not offered, so nothing bypasses the agent.
  const quickActions = !analyst && !officeOn;
  const [workPack, setWorkPack] = useState<WorkPack>(EMPTY_PACK);
  const [taskParams, setTaskParams] = useState<ParamRow[]>([]);
  // E32 S8b: the sample role of the work pack (one chosen file or a library template).
  const [taskSample, setTaskSample] = useState<SampleChoice | null>(null);
  const [taskWithReport, setTaskWithReport] = useState(false);
  const [workPackOpen, setWorkPackOpen] = useState(false);
  // R-M3: the switch at the input. Chat never turns into a task by itself (the
  // box only offers one); task runs the message as a task.
  const [officeMode, setOfficeMode] = useState<"chat" | "task">("chat");
  // E64: chosen files turned a chat into a task; the switch shows it, and
  // clearing the selection (or "Back to chat") puts the chat back.
  const [packFromChat, setPackFromChat] = useState(false);
  // R-K3: the box refused the work pack as larger than one run reads; the
  // choice (batches, the first files, a file type) starts it again.
  const [packLimit, setPackLimit] = useState<{ query: string; coverage: OfficeCoverage } | null>(
    null,
  );
  function resetTaskRole() {
    setTaskParams([]);
    setTaskSample(null);
    setTaskWithReport(false);
  }
  function chooseOfficeMode(mode: "chat" | "task") {
    setOfficeMode(mode);
    setPackFromChat(false);
    if (mode === "chat") {
      setWorkPackOpen(false);
      setWorkPack(EMPTY_PACK);
      resetTaskRole();
    }
  }
  /** The work pack changed in the panel. Opening the panel changes nothing;
   *  the first chosen file makes the message a task, visibly. */
  function changeWorkPack(next: WorkPack) {
    setWorkPack(next);
    setPackLimit(null);
    if (packSize(next) > 0) {
      if (officeMode === "chat") {
        setPackFromChat(true);
        setOfficeMode("task");
      }
    } else if (packFromChat) {
      setPackFromChat(false);
      setOfficeMode("chat");
    }
  }
  function clearWorkPack() {
    setWorkPackOpen(false);
    setWorkPack(EMPTY_PACK);
    setPackLimit(null);
    resetTaskRole();
    if (packFromChat) setOfficeMode("chat");
    setPackFromChat(false);
  }
  const [watchlist, setWatchlist] = useState(false);
  // E33: relationship analysis exists on this box (GRAPH_URL). Unknown until the
  // box answers, so the view's button never flashes up on a box without one; an
  // adapter from before E33 does not say and always had it.
  const [graphAvailable, setGraphAvailable] = useState<boolean | null>(null);
  // The view's name and a fresh chat's typical questions, from the box's domain
  // profile; null while unknown or after a failure (the neutral defaults).
  const [starterInfo, setStarterInfo] = useState<ChatStartersInfo | null>(null);
  const graphLabel = starterInfo?.graphLabel || tm("Connections");
  // Concept 5.2: the case reference / legal basis of this session's queries,
  // and whether the box requires one (/status app.purpose).
  const [purposeConfig, setPurposeConfig] = useState<AdapterPurposeConfig>({
    mode: "off",
    fields: ["case_ref", "legal_basis"],
    require: "any",
    legalBases: [],
    caseRefPattern: null,
    caseNumbering: false,
  });
  const [purposeValue, setPurposeValue] = useState<RequestPurpose>({});
  const [purposeDialog, setPurposeDialog] = useState(false);
  // The case a numbering box issued with the first send continues from then on.
  useEffect(
    () =>
      onCaseRefIssued((caseRef) =>
        setPurposeValue((current) => ({ ...current, caseRef, caseMode: "existing" })),
      ),
    [],
  );
  // The task list's case filter: the box filters (the whole number), the numbers
  // offered are the earlier cases the user may see.
  const [caseFilter, setCaseFilter] = useState("");
  const [caseOptions, setCaseOptions] = useState<AdapterCase[]>([]);
  const caseFilterRef = useRef(caseFilter);
  caseFilterRef.current = caseFilter;
  const casesOffered = purposeConfig.mode !== "off" && purposeConfig.fields.includes("case_ref");
  const purposeCaseNumbering = casesOffered && purposeConfig.caseNumbering;
  // A case filter that matches no task keeps the panel, so the filter can be undone.
  const showJobsPanel =
    backgroundJobs.length > 0 || jobsError || jobsSupported === false || caseFilter !== "";
  useEffect(() => {
    if (!casesOffered || boxState !== "online") return;
    let live = true;
    adapterCaseList({ limit: 200 })
      .then((res) => {
        if (live) setCaseOptions(res.cases);
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [casesOffered, boxState, purposeValue.caseRef]);
  useEffect(() => {
    try {
      const saved = sessionStorage.getItem(appKey("vivesec.purpose"));
      if (saved) setPurposeValue(JSON.parse(saved) as RequestPurpose);
    } catch {
      // Unreadable storage: ask again.
    }
  }, []);
  useEffect(() => {
    setRequestPurpose(purposeValue);
    try {
      sessionStorage.setItem(appKey("vivesec.purpose"), JSON.stringify(purposeValue));
    } catch {
      // The purpose still travels with this tab's queries.
    }
  }, [purposeValue]);
  const purposeMissing = purposeIncomplete(purposeConfig, purposeValue);
  const recordsHidden = !officeApp && starterInfo?.recordsRestricted === true;
  const purposeLabel = [
    purposeConfig.fields.includes("case_ref")
      ? purposeConfig.caseNumbering && purposeValue.caseMode === "new"
        ? tm("New case")
        : purposeValue.caseRef
      : "",
    purposeConfig.fields.includes("legal_basis") ? purposeValue.legalBasis : "",
  ]
    .filter(Boolean)
    .join(" · ");

  const probeBox = useCallback(async () => {
    setBoxState((s) => (s === "online" ? s : "probing"));
    try {
      const h = await ragHealth();
      setBoxState(h.ok ? "online" : "offline");
      setBoxDetail(h.ok ? (h.mode ?? "") : (h.error ?? ""));
      const shutdown = h.ok ? (h.shutdown ?? null) : null;
      setBoxShutdown(shutdown);
      setBoxShutdownState(shutdown);
      setVoiceCaps({ stt: Boolean(h.voice?.stt), tts: Boolean(h.voice?.tts) });
      if (h.ok) setBoxVersion(h.version ?? null);
      if (h.ok) setAppMode(h.app?.mode === "analyst" ? "analyst" : "workspace");
      if (h.ok) setWatchlist(Boolean(h.app?.watchlist));
      if (h.ok) setGraphAvailable(h.app?.graph ?? true);
      if (h.ok) setOfficeAgent(Boolean(h.app?.officeAgent));
      if (h.ok && h.app) setPurposeConfig(h.app.purpose);
      if (h.ok) suggestLang(h.app?.defaultLanguage);
      if (h.ok) {
        const policy = h.chatPolicy;
        setChatPolicy(policy && ["locked_hybrid", "selectable_grounded", "selectable_hybrid"].includes(policy.policy)
          ? { ...policy, allow_switch: policy.policy !== "locked_hybrid",
              default_profile: policy.policy === "selectable_grounded" ? "grounded" : "hybrid" }
          : { policy: "locked_grounded", default_profile: "grounded", allow_switch: false });
      }
      return h.ok;
    } catch (err) {
      setBoxState("offline");
      setBoxDetail(err instanceof Error ? err.message : "unreachable");
      return false;
    }
  }, [suggestLang]);

  useEffect(() => {
    void probeBox();
    // Re-probe while offline so the UI recovers on its own once the box is back.
    const id = window.setInterval(() => {
      setBoxState((s) => {
        if (s !== "offline") return s;
        void probeBox();
        return s;
      });
    }, 15_000);
    return () => window.clearInterval(id);
  }, [probeBox]);

  // The shutdown comes and goes while the page is open: look again now and then.
  useEffect(() => {
    if (boxState !== "online") return;
    const id = window.setInterval(() => void probeBox(), 20_000);
    return () => window.clearInterval(id);
  }, [boxState, probeBox]);

  // A box restart (release) brings it back online, possibly with a new UI bundle.
  const uiUpdateAvailable = useUiUpdateAvailable(
    boxState === "online" ? (boxVersion?.release ?? "online") : boxState,
  );
  useEffect(() => {
    const draft = keptDraft();
    if (draft) setInput((current) => current || draft);
  }, []);
  // The unsent text outlives a reload and the ViVeSecBox redrawing its AI tab
  // (R-Kö6). The first run is the empty input before the kept one is put back.
  const draftKeptRef = useRef(false);
  useEffect(() => {
    if (!draftKeptRef.current) {
      draftKeptRef.current = true;
      return;
    }
    keepDraft(input);
  }, [input]);

  /* ---------- Drive (the ACL boundary: one drive = one corpus) ----------
     In production the ViVeSecBox session pins the drive. The picker below is a
     demo/test affordance the server only advertises when it is explicitly
     enabled (ADAPTER_DEMO_DRIVE_PICKER=1). */
  const [drives, setDrives] = useState<DriveInfo[]>([]);
  const [drivePicker, setDrivePicker] = useState(false);
  const [drive, setDrive] = useState<string>("");
  // The ViVeSecBox named no drive (not opened from a room with a drive) and
  // none is granted: the box refuses every drive-bound call, so say why.
  const [noDrive, setNoDrive] = useState(false);
  // The box refused a request for want of a room (Missing VVS-Drive header):
  // the composer then says so instead of the raw header error. Only the box
  // can tell, as a paired host may supply the drive itself.
  const [noRoom, setNoRoom] = useState(false);
  useEffect(() => {
    if (drive) setNoRoom(false);
  }, [drive]);
  // An investigation opened on another drive does not carry over.
  useEffect(() => setGraphInitial(null), [drive]);

  /* ---------- Search scope (which drives the answer may draw from) --------
     The entitlement is resolved on the box and never reaches the browser, so
     the UI can only narrow what /ui/scope reports; the adapter re-validates
     every request anyway. R-K5: by default only the active drive is searched;
     every drive ("all") or a set of them is a deliberate, remembered choice. */
  const [scopeDrives, setScopeDrives] = useState<ScopeDrive[]>([]);
  // The scope of the drive on screen has been read (the drive it was read for).
  const [scopeFor, setScopeFor] = useState("");
  const [scopeChoice, setScopeChoice] = useState<ScopeChoice>({ mode: "active", drives: [] });
  // The box named no drive: the user picks the active one in the header.
  const [driveChoosable, setDriveChoosable] = useState(false);
  // The drives came from the box probe: a drive without a synced file is not
  // among them yet (it cannot be confirmed), which the UI says.
  const [scopeProbed, setScopeProbed] = useState(false);
  // AC9: name prefixes the box leaves out of the search (/ui/scope).
  const [excludeMarkers, setExcludeMarkers] = useState<string[]>([]);
  const [drivePicking, setDrivePicking] = useState(false);
  const activeRoot = (drive || "").replace(/\/+$/, "");
  const driveName = activeRoot.split("/").pop() ?? "";
  /** The drives a request narrows to; [] = every drive the box grants (one
   *  drive only, or "all" chosen). */
  const selectedDrives = useMemo(() => {
    // AK8: the analyst app (Matrix) offers no "Search in" choice and its active
    // room is only the first one granted, so a chat searches every room the box
    // grants, like Explore; an opened conversation keeps the drives it was
    // started with (the box continues it only under them).
    if (appMode === "analyst") return conversationId !== null ? conversationDrives : [];
    if (scopeFor !== drive) return activeRoot ? [activeRoot] : [];
    if (scopeDrives.length <= 1 || scopeChoice.mode === "all") return [];
    if (scopeChoice.mode === "pick") {
      const entitled = new Set(scopeDrives.map((d) => d.path));
      const kept = scopeChoice.drives.filter((path) => entitled.has(path));
      if (kept.length) return kept;
    }
    return activeRoot ? [activeRoot] : [];
  }, [
    appMode,
    conversationId,
    conversationDrives,
    scopeFor,
    drive,
    scopeDrives,
    scopeChoice,
    activeRoot,
  ]);
  // E33: asked again for another drive, scope or language (the box counts the
  // data behind each question in that scope); a failure keeps the neutral list.
  const starterScope = selectedDrives.join("\n");
  useEffect(() => {
    if (boxState !== "online" || officeApp || appMode === null) return;
    let live = true;
    listChatStarters(
      lang.toLowerCase(),
      drive || undefined,
      starterScope ? starterScope.split("\n") : undefined,
    )
      .then((info) => live && setStarterInfo(info))
      .catch(() => live && setStarterInfo(null));
    return () => {
      live = false;
    };
  }, [boxState, officeApp, appMode, lang, drive, starterScope]);
  const scopeMulti =
    selectedDrives.length > 1 || (selectedDrives.length === 0 && scopeDrives.length > 1);
  const driveScope = useMemo(
    () => ({ drives: scopeDrives, active: activeRoot, multi: scopeMulti }),
    [scopeDrives, activeRoot, scopeMulti],
  );
  // For the thread callbacks, which outlive a render.
  const multiDriveRef = useRef(false);
  const activeRootRef = useRef("");
  useEffect(() => {
    multiDriveRef.current = scopeDrives.length > 1;
    activeRootRef.current = activeRoot;
  }, [scopeDrives, activeRoot]);

  // The drive binding comes from the box (/ui/init). If the box was unreachable
  // when the page loaded, keep asking whenever it is reachable again: every
  // drive-bound feature (file panel, scope, jobs) waits on this value.
  useEffect(() => {
    if (drive || boxState === "offline") return;
    let cancelled = false;
    listDrives()
      .then((d) => {
        if (cancelled) return;
        setDrivePicker(d.picker);
        setDrives(d.drives);
        setNoDrive(Boolean(d.noDrive));
        const saved =
          typeof window !== "undefined"
            ? window.localStorage.getItem(appKey("vivesec_drive"))
            : null;
        const known = (p: string | null) =>
          !!p && (!d.drives.length || d.drives.some((x) => x.path === p));
        setDrive(d.picker && known(saved) ? (saved as string) : d.current);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setDrive("");
        if (NO_ROOM_ERROR.test(err instanceof Error ? err.message : "")) setNoRoom(true);
      });
    return () => {
      cancelled = true;
    };
  }, [drive, boxState]);

  useEffect(() => {
    setScopeChoice(readScopeChoice());
  }, []);
  // The box keeps the "Search in" choice (R-A2); false until it says so.
  const scopeOnBoxRef = useRef(false);

  useEffect(() => {
    if (!drive || boxState !== "online") return;
    let cancelled = false;
    void listScope(drive).then((scope) => {
      if (cancelled) return;
      setScopeDrives(scope.drives);
      setDriveChoosable(scope.choosable);
      setScopeProbed(scope.choosable && scope.source === "box-probe");
      setExcludeMarkers(scope.excludeMarkers);
      if (scope.ok && scope.search !== undefined) {
        scopeOnBoxRef.current = true;
        if (scope.search) {
          setScopeChoice(scope.search);
        } else {
          // The first time: the browser's earlier choice moves to the box.
          const local = readScopeChoice();
          setScopeChoice(local);
          if (local.mode !== "active") {
            void saveSearchChoice(local, drive)
              .then(forgetLocalScopeChoice)
              .catch(() => undefined);
          } else {
            forgetLocalScopeChoice();
          }
        }
      }
      setScopeFor(drive);
    });
    return () => {
      cancelled = true;
    };
  }, [drive, boxState]);

  /** Keeps a "Search in" choice: on the box when it keeps it, else in the browser. */
  const persistScopeChoice = useCallback(
    (next: ScopeChoice) => {
      if (!scopeOnBoxRef.current) {
        saveScopeChoice(next);
        return;
      }
      forgetLocalScopeChoice();
      void saveSearchChoice(next, drive || undefined).catch((error: unknown) => {
        toast.error(
          `${tm("The search choice could not be saved on the box.")}${error instanceof Error && error.message ? ` (${error.message})` : ""}`,
        );
      });
    },
    [drive, tm],
  );

  function rememberScopeChoice(next: ScopeChoice) {
    setScopeChoice(next);
    persistScopeChoice(next);
  }

  /** R-K5: the user picks the active drive when the box named none. The box
   *  keeps the pick and accepts only a drive it grants; the answer is the
   *  drive it now uses, which the whole screen follows. */
  async function chooseDrive(path: string) {
    if (path === activeRoot) return;
    setDrivePicking(true);
    try {
      const active = await chooseActiveDrive(path, drive || undefined);
      if (active) selectDrive(active, false);
    } catch (error) {
      toast.error(
        `${tm("The active drive could not be changed.")}${error instanceof Error && error.message ? ` (${error.message})` : ""}`,
      );
    } finally {
      setDrivePicking(false);
    }
  }

  /* ---------- File store (standalone box, E27 S5) ----------
     Only a box that keeps the files itself answers /ui/store/info; on a
     ViVeSecBox-integrated box the ViVeSecBox owns them and nothing is shown. */
  const [storeAvailable, setStoreAvailable] = useState(false);
  const [storeOpen, setStoreOpen] = useState(false);
  useEffect(() => {
    if (!drive || boxState !== "online") return;
    let cancelled = false;
    void storeInfo(drive)
      .then((info) => {
        if (!cancelled) setStoreAvailable(Boolean(info));
      })
      .catch(() => {
        if (!cancelled) setStoreAvailable(false);
      });
    return () => {
      cancelled = true;
    };
  }, [drive, boxState]);

  /** Metadata for every file seen so far, keyed by box path. Browsing only
   *  loads one folder at a time, but citations point anywhere in the drive. */
  const fileIndexRef = useRef(new Map<string, DriveFile>());

  const rememberFiles = useCallback((list: DriveFile[]) => {
    for (const f of list) fileIndexRef.current.set(f.id, f);
  }, []);

  /** R-K5 3/3: the drives the file panel shows follow "Search in": the one
   *  selected drive, or the selected ones ("all" = every granted drive) as
   *  folders at a common root. Browsing never moves the active drive: every
   *  request is still made from it, only the path points elsewhere, and the
   *  box checks that path against the drives it grants. */
  const browseKey = useMemo(() => {
    if (scopeDrives.length <= 1) return activeRoot;
    const picked = new Set(selectedDrives);
    const shown = scopeDrives
      .map((d) => d.path.replace(/\/+$/, ""))
      .filter((path) => !picked.size || picked.has(path));
    // The scope of a newly active drive is still on its way.
    return shown.length ? shown.join("\u0000") : activeRoot;
  }, [scopeDrives, selectedDrives, activeRoot]);
  const browseDrives = useMemo(() => (browseKey ? browseKey.split("\u0000") : []), [browseKey]);
  const browseMulti = browseDrives.length > 1;
  const browseRootOf = useCallback(
    (path: string) =>
      browseDrives.find((root) => path === root || path.startsWith(`${root}/`)) ?? "",
    [browseDrives],
  );
  const driveNameOf = useCallback(
    (root: string) => {
      if (scopeDrives.length <= 1 && root === activeRoot) return driveName;
      const known = scopeDrives.find((d) => d.path.replace(/\/+$/, "") === root);
      return known?.name || root.split("/").pop() || "";
    },
    [scopeDrives, activeRoot, driveName],
  );
  // Only the latest listing may fill the panel when folders are opened quickly.
  const listingRef = useRef(0);
  // The drive of the folder on screen; "" only at the common root of several.
  const cwdRoot = browseRootOf(cwd) || (browseMulti ? "" : (browseDrives[0] ?? ""));
  const browseLocations = useMemo<BrowseFolder[]>(
    () =>
      browseDrives.map((path) => ({
        path,
        name: driveNameOf(path),
        drive: true,
        active: path === activeRoot,
      })),
    [browseDrives, driveNameOf, activeRoot],
  );

  const loadFolder = useCallback(
    async (rootPath: string, folderPath?: string) => {
      const root = rootPath.replace(/\/+$/, "");
      const path = folderPath || root;
      const ticket = ++listingRef.current;
      setFilesLoading(true);
      setFilesError("");
      try {
        const res = await listDriveChildren({ data: { drive, root, path } });
        if (ticket !== listingRef.current) return;
        if (!res.ok) throw new Error(res.error || "file listing failed");
        const rootSlash = root + "/";
        const nextFiles = res.entries
          .filter((e) => e.file)
          .map((e) => toDriveFile(e, rootSlash))
          .sort((a, b) => a.name.localeCompare(b.name));
        const nextFolders = res.entries
          .filter((e) => !e.file)
          .map((e) => ({ path: e.path, name: e.name }))
          .sort((a, b) => a.name.localeCompare(b.name));
        rememberFiles(nextFiles);
        setFiles(nextFiles);
        setFolders(nextFolders);
        setCwd(path);
      } catch (err) {
        if (ticket !== listingRef.current) return;
        setFiles([]);
        setFolders([]);
        setFilesError(err instanceof Error ? err.message : "file listing failed");
      } finally {
        if (ticket === listingRef.current) setFilesLoading(false);
      }
    },
    [rememberFiles, drive],
  );

  /** The common root of several browsed drives: each drive is a folder. */
  const showDriveRoots = useCallback(() => {
    ++listingRef.current;
    setFilesLoading(false);
    setFilesError("");
    setFiles([]);
    setFolders(browseLocations);
    setCwd("");
  }, [browseLocations]);

  /** Open a folder of the panel; "" is the common root of several drives. */
  const openBrowseFolder = useCallback(
    (path: string) => {
      const root = browseRootOf(path);
      if (!root) {
        if (browseMulti) showDriveRoots();
        else if (browseDrives[0]) void loadFolder(browseDrives[0]);
        return;
      }
      void loadFolder(root, path);
    },
    [browseRootOf, browseMulti, browseDrives, showDriveRoots, loadFolder],
  );
  const openBrowseFolderRef = useRef(openBrowseFolder);
  useEffect(() => {
    openBrowseFolderRef.current = openBrowseFolder;
  }, [openBrowseFolder]);

  // A changed "Search in" (or drive) starts the panel at the top again.
  useEffect(() => {
    if (!drive || boxState !== "online" || analyst || !browseKey) return;
    openBrowseFolderRef.current(browseKey.includes("\u0000") ? "" : browseKey);
  }, [browseKey, drive, boxState, analyst]);

  // Searching spans the selected drives, so it goes back to the box (`#search
  // files:`) instead of filtering the folder currently on screen.
  useEffect(() => {
    const term = driveSearch.trim();
    if (term.length < 2) {
      setSearchHits(null);
      setSearchTruncated(false);
      return;
    }
    if (!drive || boxState !== "online") return;
    let cancelled = false;
    // One granted drive: no narrowing, as before. Several: the selected ones
    // (none = every granted drive); the active one until the scope is read.
    const narrow =
      selectedDrives.length && (scopeDrives.length > 1 || scopeFor !== drive)
        ? selectedDrives
        : undefined;
    const timer = setTimeout(async () => {
      const res = await listDriveFiles({ data: { drive, pattern: term, drives: narrow } });
      if (cancelled) return;
      const hits = res.ok
        ? res.files.map((f) =>
            toDriveFile(f, (browseRootOf(f.path) || drive.replace(/\/+$/, "")) + "/"),
          )
        : [];
      rememberFiles(hits);
      setSearchHits(hits);
      setSearchTruncated(Boolean(res.truncated));
    }, 250);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [
    driveSearch,
    drive,
    boxState,
    rememberFiles,
    scopeDrives,
    scopeFor,
    selectedDrives,
    browseRootOf,
  ]);

  function selectDrive(path: string, demo = true) {
    setDrive(path);
    if (demo && typeof window !== "undefined") {
      window.localStorage.setItem(appKey("vivesec_drive"), path);
    }
    setPreviewFile(null);
    setPreviewCitation(null);
    setDriveSearch("");
  }

  /* ---------- Results column ---------- */
  const markResult = useCallback((id: string) => {
    setResultIds((prev) => new Set(prev).add(id));
  }, []);
  const chatMessages = useMemo(
    () => messages.filter((m) => !resultIds.has(m.id) &&
      (m.role === "system" || (messageProfiles[m.id] ?? "grounded") === chatProfile)),
    [messages, resultIds, messageProfiles, chatProfile],
  );
  // Nothing asked yet: the composer sits under the opening, mid-column; the
  // first message sends it to the bottom.
  const freshChat = !chatMessages.some((m) => m.role !== "system");
  const resultMessages = useMemo(
    () => messages.filter((m) => resultIds.has(m.id)),
    [messages, resultIds],
  );
  const activeBackgroundJobs = backgroundJobs.filter(
    (job) => job.status === "queued" || job.status === "running",
  ).length;
  // R-M13: an answered task goes on in a new run; one row per task, the latest.
  const supersededJobIds = useMemo(() => {
    const listed = new Set(backgroundJobs.map((job) => job.job_id));
    return new Set(
      backgroundJobs
        .filter((job) => job.answered_by && listed.has(job.answered_by))
        .map((job) => job.job_id),
    );
  }, [backgroundJobs]);
  const unseenBackgroundJobs = backgroundJobs.filter(
    (job) => needsAttention(job) && !supersededJobIds.has(job.job_id),
  ).length;
  // What "All" counts: the rows the list shows (one per task, R-M13).
  const listedBackgroundJobs = backgroundJobs.length - supersededJobIds.size;
  // R-A1: a job that ended while the user was elsewhere (another run open, or
  // another browser tab) is announced once: a toast in the visible tab, the
  // tab title when hidden, and the browser's notification only if allowed.
  const jobStatusRef = useRef(new Map<string, string>());
  const selectedJobIdRef = useRef<string | null>(null);
  selectedJobIdRef.current = selectedJobId;
  const backgroundJobsRef = useRef(backgroundJobs);
  backgroundJobsRef.current = backgroundJobs;
  // Jobs that ended while this page was hidden: announced when the user returns.
  const missedJobsRef = useRef(new Set<string>());
  const [systemNoticeOffer, setSystemNoticeOffer] = useState(canAskSystemNotice);
  const announceJob = (job: BackgroundJob) => {
    const outcome =
      job.status === "done"
        ? (officeOutcomeText(job.task_status, tm, false) ?? tm("Completed"))
        : job.status === "interrupted"
          ? interruptedText(job.error, tm)
          : tm("Failed");
    const label = officeJobLabel(job, tm) || tm("Background task");
    // F2: a scheduled run says how it ended (saved where, waits for approval, did not run).
    const scheduled = job.schedule
      ? scheduleOutcomeText(
          job.schedule,
          tm,
          job.schedule.path ? job.schedule.path.split("/").slice(-2).join("/") : undefined,
        )
      : null;
    toast(scheduled ? tm("Scheduled task") : tm("Task finished"), {
      description: `${label} · ${scheduled ?? outcome}`,
      duration: 15_000,
      action: { label: tm("Open"), onClick: () => openJob(job.job_id) },
    });
  };
  const announceJobRef = useRef(announceJob);
  announceJobRef.current = announceJob;
  // F2: the runs the box made while nobody looked; changes the schedule list too.
  const scheduleRefreshKey = backgroundJobs
    .filter((job) => job.schedule_id && !isActiveJob(job.status))
    .map((job) => job.job_id)
    .join(",");
  useEffect(() => {
    const before = jobStatusRef.current;
    for (const job of backgroundJobs) {
      const was = before.get(job.job_id);
      before.set(job.job_id, job.status);
      if (
        !was &&
        job.schedule_id &&
        needsAttention(job) &&
        document.visibilityState === "visible" &&
        selectedJobIdRef.current !== job.job_id &&
        (job.finished ?? 0) > Date.now() / 1000 - 7 * 86400
      ) {
        // A scheduled run that ended while the user was away: told once, at the next visit.
        if (claimNotice("toast", job.job_id)) announceJob(job);
        continue;
      }
      if (!was || !isActiveJob(was) || !needsAttention(job) || supersededJobIds.has(job.job_id)) {
        continue;
      }
      const visible = document.visibilityState === "visible";
      if (visible && selectedJobIdRef.current === job.job_id) continue;
      if (visible) {
        if (claimNotice("toast", job.job_id)) announceJob(job);
        continue;
      }
      if (systemNoticeAllowed() && claimNotice("system", job.job_id)) {
        const outcome =
          job.status === "done"
            ? (officeOutcomeText(job.task_status, tm, false) ?? tm("Completed"))
            : job.status === "interrupted"
              ? interruptedText(job.error, tm)
              : tm("Failed");
        showSystemNotice(
          tm("Task finished"),
          `${officeJobLabel(job, tm) || tm("Background task")} · ${outcome}`,
          job.job_id,
        );
      } else {
        missedJobsRef.current.add(job.job_id);
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [backgroundJobs]);
  useEffect(() => {
    const back = () => {
      if (document.visibilityState !== "visible") return;
      for (const id of [...missedJobsRef.current]) {
        missedJobsRef.current.delete(id);
        const job = backgroundJobsRef.current.find((item) => item.job_id === id);
        if (job && needsAttention(job) && selectedJobIdRef.current !== id && claimNotice("toast", id)) {
          announceJobRef.current(job);
        }
      }
    };
    document.addEventListener("visibilitychange", back);
    return () => document.removeEventListener("visibilitychange", back);
  }, []);
  useEffect(() => {
    const base = document.title.replace(/^\(\d+\) /, "");
    const apply = () => {
      document.title =
        unseenBackgroundJobs > 0 && document.hidden ? `(${unseenBackgroundJobs}) ${base}` : base;
    };
    apply();
    document.addEventListener("visibilitychange", apply);
    return () => {
      document.removeEventListener("visibilitychange", apply);
      document.title = base;
    };
  }, [unseenBackgroundJobs]);
  // The results column is a master-detail view: either the list of runs, or a
  // single opened result. Job cards exist only in the detail view; cards from
  // foreground quick actions stay under the list.
  const inlineResultMessages = resultMessages.filter(
    (message) => !message.id.startsWith("job-"),
  );
  const selectedJob = backgroundJobs.find((job) => job.job_id === selectedJobId) ?? null;
  const selectedJobMessage =
    resultMessages.find((message) => message.id === `job-${selectedJobId ?? ""}`) ?? null;
  const jobGroups = useMemo(() => {
    const needle = jobSearch.trim().toLowerCase();
    const midnight = new Date();
    midnight.setHours(0, 0, 0, 0);
    const todayTs = midnight.getTime() / 1000;
    const active: BackgroundJob[] = [];
    const today: BackgroundJob[] = [];
    const earlier: BackgroundJob[] = [];
    for (const job of backgroundJobs) {
      if (supersededJobIds.has(job.job_id)) continue;
      if (needle && !officeJobLabel(job, tm).toLowerCase().includes(needle)) continue;
      const running = job.status === "queued" || job.status === "running";
      if (jobFilter === "active" && !running) continue;
      if (jobFilter === "new" && !needsAttention(job)) continue;
      if (running) active.push(job);
      else if ((job.finished ?? job.created ?? 0) >= todayTs) today.push(job);
      else earlier.push(job);
    }
    return { active, today, earlier, total: active.length + today.length + earlier.length };
  }, [backgroundJobs, jobFilter, jobSearch, supersededJobIds, tm]);
  // Headings only help when there is more than one group to tell apart.
  const jobGroupHeadings =
    [jobGroups.active.length, jobGroups.today.length, jobGroups.earlier.length].filter(Boolean)
      .length > 1;
  const earlierJobsVisible =
    earlierJobsOpen || (!jobGroups.active.length && !jobGroups.today.length);
  const lastResultId = resultMessages[resultMessages.length - 1]?.id ?? null;

  const scrollResultIntoView = useCallback((id: string) => {
    window.requestAnimationFrame(() => {
      const container = resultScrollRef.current;
      const el = container?.querySelector<HTMLElement>(`[data-result-id="${id}"]`);
      if (!container || !el) return;
      const top =
        el.getBoundingClientRect().top -
        container.getBoundingClientRect().top +
        container.scrollTop -
        8;
      container.scrollTo({ top, behavior: "smooth" });
    });
  }, []);

  /** Jump from the conversation reference to the card itself. */
  const focusResult = useCallback(
    (id: string) => {
      setMobilePane("results");
      scrollResultIntoView(id);
    },
    [scrollResultIntoView],
  );

  useEffect(() => {
    if (lastResultId) scrollResultIntoView(lastResultId);
  }, [lastResultId, scrollResultIntoView]);

  useEffect(() => {
    const container = scrollRef.current;
    if (!container) return;
    const last = chatMessages[chatMessages.length - 1];
    if (!last) return;
    // For AI answers, align the start of the answer with the top of the viewport
    // so users don't have to scroll back up to read the beginning. For user
    // messages, keep the classic scroll-to-bottom so the just-sent message and
    // typing indicator are visible.
    const id = window.requestAnimationFrame(() => {
      if (last.role === "ai") {
        const el = container.querySelector<HTMLElement>(`[data-msg-id="${last.id}"]`);
        if (el) {
          // Compute offset using bounding rects to avoid offsetParent quirks
          // (offsetTop is relative to the nearest positioned ancestor, which
          // is not always the scroll container). This keeps the AI message
          // header (avatar + name) anchored to the top of the visible area.
          const cRect = container.getBoundingClientRect();
          const eRect = el.getBoundingClientRect();
          const top = eRect.top - cRect.top + container.scrollTop - 8;
          container.scrollTo({ top, behavior: "smooth" });
          return;
        }
      }
      container.scrollTo({ top: container.scrollHeight, behavior: "smooth" });
    });
    return () => window.cancelAnimationFrame(id);
  }, [chatMessages]);

  /* ---------- Tail spacer ----------
     The last answer has to be able to scroll its top to the top of the
     viewport, which needs some empty room below it. A fixed spacer (e.g. 70vh)
     overshoots: once the last answer is tall enough you can keep scrolling into
     nothing. So the spacer is exactly "viewport minus the last message" — and
     only for answers, so a short conversation has nothing to scroll at all. */
  const [tailSpace, setTailSpace] = useState(0);
  useEffect(() => {
    const container = scrollRef.current;
    const last = chatMessages[chatMessages.length - 1];
    if (!container || !last || last.role !== "ai") {
      setTailSpace(0);
      return;
    }
    const el = container.querySelector<HTMLElement>(`[data-msg-id="${last.id}"]`);
    if (!el) {
      setTailSpace(0);
      return;
    }
    const measure = () => {
      // 24px keeps the column gap + bottom padding from adding dead space.
      const need = container.clientHeight - el.getBoundingClientRect().height - 24;
      setTailSpace(Math.max(0, Math.round(need)));
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(container);
    ro.observe(el);
    return () => ro.disconnect();
  }, [chatMessages]);

  // Global keyboard shortcuts: "/" focuses input + opens slash menu, Esc closes it
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      const t = e.target as HTMLElement | null;
      const tag = t?.tagName;
      const typing = tag === "INPUT" || tag === "TEXTAREA" || (t?.isContentEditable ?? false);
      if (e.key === "/" && !typing && !e.metaKey && !e.ctrlKey && !e.altKey) {
        e.preventDefault();
        textareaRef.current?.focus();
        setInput((v) => (v.startsWith("/") ? v : "/"));
        setShowSlash(true);
      } else if (e.key === "Escape" && showSlash) {
        setShowSlash(false);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [showSlash]);

  /* ---------- Signed-in identity ----------
     The ViVeSecBox session carries the user; until it hands one over, the
     localized label stands in. */
  const [userName, setUserName] = useState("");
  const senderName = userName || t.youLabel;

  useEffect(() => {
    if (userName || boxState === "offline") return;
    let cancelled = false;
    sessionUser()
      .then((name) => {
        if (!cancelled) setUserName(name);
      })
      .catch(() => {
        if (!cancelled) setUserName("");
      });
    return () => {
      cancelled = true;
    };
  }, [userName, boxState]);

  /* ---------- Send / commands ---------- */
  function pushUser(text: string) {
    const id = uid();
    setMessageProfiles((profiles) => ({ ...profiles, [id]: chatProfile }));
    setMessages((m) => [...m, { id, role: "user", name: senderName, ts: nowTs(), text }]);
    return id;
  }
  function pushAi(msg: Message) {
    setMessageProfiles((profiles) => ({ ...profiles, [msg.id]: chatProfile }));
    setTimeout(() => setMessages((m) => [...m, msg]), AI_REPLY_DELAY_MS);
  }

  // Corporate Data Insight (/data): platform telemetry read from the box
  // itself. Values the box does not report are shown as "no data".
  function runData(pane: "chat" | "results" = "chat") {
    const c = getDataInsightCopy(lang);
    const introId = uid();
    const cardId = uid();
    if (pane === "results") {
      markResult(introId);
      markResult(cardId);
    }
    const request = platformInsight().then(
      (insight) => ({ insight: insight.ok ? insight : null, error: insight.error }),
      (err: unknown) => ({ insight: null, error: err instanceof Error ? err.message : "error" }),
    );
    pushAi({ id: introId, role: "ai", name: c.persona, ts: nowTs(), kind: "text", text: c.intro });
    pushAi({ id: cardId, role: "ai", name: c.persona, ts: nowTs(), kind: "data", insight: null });
    // On the box the telemetry answers in ~200 ms, i.e. before the staged card
    // is in state; patching it right away would land on nothing and leave the
    // card loading forever. This timer is queued after the card's own.
    setTimeout(() => {
      void request.then(({ insight, error }) =>
        setMessages((all) =>
          all.map((m) =>
            m.id === cardId && "kind" in m && m.kind === "data" ? { ...m, insight, error } : m,
          ),
        ),
      );
    }, AI_REPLY_DELAY_MS);
  }

  /* ---------- The single answer path: the AI Box ----------
     Every command maps to a spec quick action (F1-F7); /data is the only
     UI-side command and reads platform telemetry instead of the corpus. */

  /** Build a live card out of an adapter answer, keeping the structure the
   *  task instruction asked for. Falls back to the plain answer card whenever
   *  the model's output does not match — never invents content. */
  function buildLiveMessage(
    id: string,
    action: LiveAction | undefined,
    label: string,
    res: Awaited<ReturnType<typeof askRag>>,
    fileHits?: FileHit[],
    question?: string,
  ): Message {
    const citations: Citation[] = res.citations.map((c) => ({
      rank: c.rank,
      // the company profile is not a file: it has no path to open
      fileId: c.origin ? "" : c.fileId || c.source,
      page: typeof c.chunk === "number" ? c.chunk : 0,
      label: c.label,
      snippet: c.snippet,
      score: c.score,
      terms: [],
      ocrQuality: c.ocrQuality,
      sourceKind: c.sourceKind,
      origin: c.origin,
    }));
    const { body, audit } = splitAuditFooter(res.answer);
    const base = {
      id,
      role: "ai" as const,
      name: "ViVeSec AI",
      ts: nowTs(),
      confidence: res.confidence,
      profile: res.profile,
      audit,
      raw: res.answer,
      citations,
      auditId: res.auditId ?? res.confidence?.auditId,
      question: question ?? label,
      feedbackDrive: drive || undefined,
      investigations: res.investigations,
      suggestions: res.suggestions,
      observations: res.observations,
      officeOffer: res.officeOffer,
      proposalNote: res.proposalNote,
      sample: res.sample,
    };
    // E30 A8b: the box took the message as a task and proposed the files.
    if (res.officeProposal) {
      return {
        id,
        role: "ai",
        name: "ViVeSec AI",
        ts: base.ts,
        kind: "office_proposal",
        proposal: res.officeProposal,
        answerOnDismiss: true,
      };
    }
    const plain: Message = {
      ...base,
      kind: "search",
      query: label,
      answer: res.answer,
      citations,
      fileHits,
      clarify: res.clarify,
    };
    if (res.refused || !body.trim()) return plain;

    if (action === "summary") {
      const p = parseSummary(body);
      if (p) {
        return {
          ...base,
          kind: "summary",
          title: label,
          bullets: p.bullets,
          actions: p.actions.map((a) => ({
            id: uid(),
            text: a.text,
            assignee: a.assignee,
            done: false,
          })),
          email: p.email,
        };
      }
    }
    if (action === "report") {
      const p = parseReport(body);
      if (p) {
        return {
          ...base,
          kind: "report",
          title: label,
          metrics: p.metrics.map((m) => ({ ...m, tone: "good" as const })),
          narrative: p.narrative,
          tasks: p.tasks.map((tk) => ({
            id: uid(),
            title: tk.title,
            owner: tk.owner,
            status: toTaskStatus(tk.status),
          })),
        };
      }
    }
    if (action === "tracking") {
      const p = parseTracking(body);
      if (p) {
        return {
          ...base,
          kind: "report",
          title: label,
          metrics: p.health
            ? [
                {
                  label: "Health",
                  value: p.health,
                  tone:
                    p.health === "On Track"
                      ? ("good" as const)
                      : p.health === "At Risk"
                        ? ("warn" as const)
                        : ("bad" as const),
                },
              ]
            : [],
          narrative: p.healthNote ? [p.healthNote] : [],
          tasks: [
            ...p.milestones.map((m) => ({
              id: uid(),
              title: m,
              owner: "◆",
              status: "On Track" as const,
            })),
            ...p.tasks.map((tk) => ({
              id: uid(),
              title: tk.title,
              owner: tk.owner,
              status: toTaskStatus(tk.status),
            })),
          ],
        };
      }
    }
    if (action === "presentation") {
      const slides = parseSlides(body);
      if (slides) {
        return {
          ...base,
          kind: "deck",
          title: parseMemoTitle(body) ?? label,
          slides: slides.map((s, i) => ({
            id: uid(),
            layout:
              i === 0 ? ("title" as const) : s.chart ? ("chart" as const) : ("bullets" as const),
            title: s.title,
            subtitle: s.subtitle ?? (i === 0 ? s.bullets[0] : undefined),
            bullets: i === 0 ? undefined : s.bullets,
            chart: s.chart,
          })),
        };
      }
    }
    if (action === "memo") {
      return { ...base, kind: "memo", title: parseMemoTitle(body) ?? label, body };
    }
    return plain;
  }

  /** Spec F7 2.A — filename lookup, run alongside the content search so one
   *  /search covers both. The adapter's `#search files:` does the matching over
   *  the whole drive; one call per token keeps the old any-token behaviour. */
  async function searchFileNames(term: string): Promise<FileHit[]> {
    const tokens = Array.from(
      new Set(
        term
          .toLowerCase()
          .split(/[^\p{L}\p{N}_.-]+/u)
          .filter((t) => t.length >= 3),
      ),
    ).slice(0, 3);
    if (!tokens.length) return [];
    const rootSlash = (drive || "").replace(/\/+$/, "") + "/";
    const results = await Promise.all(
      tokens.map((t) => listDriveFiles({ data: { drive: drive || undefined, pattern: t } })),
    );
    const seen = new Map<string, FileHit>();
    for (const res of results) {
      if (!res.ok) continue;
      for (const f of res.files) {
        if (seen.has(f.path)) continue;
        const df = toDriveFile(f, rootSlash);
        fileIndexRef.current.set(df.id, df);
        seen.set(f.path, { id: df.id, name: df.name, folder: df.folder, type: df.type });
      }
    }
    return Array.from(seen.values()).slice(0, 8);
  }

  /** Puts a finished job back as a result card (once). */
  async function hydrateJob(jobId: string, isDisposed: () => boolean = () => false) {
    if (!drive || hydratedJobsRef.current.has(jobId)) return;
    hydratedJobsRef.current.add(jobId);
    try {
      const restored = await getRagJob(jobId, drive);
      if (isDisposed() || !restored.result?.ok) return;
      const action = restored.job.action as LiveAction | undefined;
      const label = restored.job.query || tm("Background result");
      const fileHits =
        action === "search" && restored.job.query
          ? await searchFileNames(restored.job.query)
          : undefined;
      const messageId = `job-${jobId}`;
      const message = buildLiveMessage(
        messageId,
        action,
        label,
        restored.result,
        fileHits,
        restored.job.query,
      );
      markResult(messageId);
      setMessages((current) =>
        current.some((item) => item.id === messageId) ? current : [...current, message],
      );
    } catch {
      hydratedJobsRef.current.delete(jobId);
    }
  }

  useEffect(() => {
    if (!selectedJobId) return;
    const job = backgroundJobs.find((item) => item.job_id === selectedJobId);
    if (job && job.status === "done" && job.kind !== "office_task") void hydrateJob(job.job_id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedJobId]);

  useEffect(() => {
    if (!drive || boxState !== "online") return;
    let disposed = false;
    let syncing = false;
    const kept = keptOpenJob();
    let reopenJobId = kept && kept.drive === drive ? kept.jobId : null;
    openJobReadRef.current = true;

    async function syncJobs() {
      if (syncing) return;
      syncing = true;
      try {
        const page = await listRagJobs(drive, caseFilterRef.current || undefined);
        if (disposed) return;
        if (page === null) {
          jobsSupportedRef.current = false;
          setJobsSupported(false);
          setBackgroundJobs([]);
          setTasksElsewhere([]);
          setJobsError("");
          return;
        }
        const jobs = page.jobs;
        setTasksElsewhere(page.elsewhere);
        jobsSupportedRef.current = true;
        setJobsSupported(true);
        // An office task started this moment may miss a listing already on
        // its way; it stays listed (and open) until the box lists it.
        const now = Date.now() / 1000;
        for (const [id, started] of startedTasksRef.current) {
          if (jobs.some((job) => job.job_id === id) || now - (started.created ?? 0) > 30) {
            startedTasksRef.current.delete(id);
          }
        }
        const listed = [...startedTasksRef.current.values(), ...jobs];
        setBackgroundJobs(listed);
        // The list stays the landing view; only a click opens a run. Keep the
        // open one open, and fall back to the list if it disappeared. The run
        // that was open before a reload (or a redraw of the ViVeSecBox tab,
        // R-Kö6) opens again with the first listing that still has it.
        const reopen =
          reopenJobId && listed.some((job) => job.job_id === reopenJobId) ? reopenJobId : null;
        reopenJobId = null;
        setSelectedJobId((current) =>
          current && listed.some((job) => job.job_id === current) ? current : reopen,
        );
        if (reopen) setMobilePane("results");
        setJobsError("");
        // The box keeps hundreds of finished jobs; only the recent ones come
        // back as cards up front (what the 7-day / 50-job chat budget used to
        // keep). An older one is loaded when it is opened.
        const recentFrom = now - HYDRATE_RECENT_DAYS * 86400;
        let hydrating = 0;
        for (const job of jobs) {
          if (job.status !== "done" || hydratedJobsRef.current.has(job.job_id)) continue;
          // An office task renders its own panel from /ui/task, not an answer card.
          if (job.kind === "office_task") continue;
          if ((job.created ?? 0) < recentFrom || hydrating >= HYDRATE_RECENT_MAX) continue;
          hydrating += 1;
          await hydrateJob(job.job_id, () => disposed);
        }
      } catch (error) {
        if (disposed) return;
        const message = error instanceof Error ? error.message : "job sync failed";
        if (NO_ROOM_ERROR.test(message)) setNoRoom(true);
        setJobsError(message);
      } finally {
        syncing = false;
      }
    }

    hydratedJobsRef.current.clear();
    jobStatusRef.current.clear();
    jobsSupportedRef.current = null;
    setJobsSupported(null);
    setSelectedJobId(null);
    void syncJobs();
    const timer = window.setInterval(() => {
      if (jobsSupportedRef.current !== false) void syncJobs();
    }, 3_000);
    return () => {
      disposed = true;
      window.clearInterval(timer);
    };
  }, [boxState, drive, caseFilter]);

  // Which run is open, kept for the next load of the page. Written only once
  // the job sync read the kept one, so the first empty state does not erase it.
  useEffect(() => {
    if (drive && openJobReadRef.current) keepOpenJob(drive, selectedJobId);
  }, [drive, selectedJobId]);

  /* ---------- Conversation threads ----------
     The list is per (drive, chat profile), exactly as the box scopes it, so
     switching either reloads it. A box without the endpoints reports null once
     and the thread UI stays hidden. */
  const threadScope = useMemo(
    () => ({ drive: drive || undefined, profile: chatProfile }),
    [drive, chatProfile],
  );

  const refreshConversations = useCallback(async () => {
    const page = await listConversations(threadScope);
    setConversationsSupported(page !== null);
    setConversations(page?.conversations ?? []);
    setHiddenConversations(page?.hidden ?? 0);
    return page ? page.conversations : null;
  }, [threadScope]);

  /** Replace the chat column with a stored thread (system line + its turns).
   *  Result-column cards (background jobs) are left alone: they belong to the
   *  job list, not to a conversation. */
  const showConversation = useCallback(
    (turns: ConversationTurn[]) => {
      const restored: Message[] = [];
      const profiles: Record<string, ChatProfile> = {};
      for (const [index, turn] of turns.entries()) {
        const id = uid();
        profiles[id] = chatProfile;
        // The stored time, in the reader's local time (as live messages show it).
        const ts = turn.ts ? hhmm(new Date(turn.ts * 1000)) : nowTs();
        if (turn.role === "user") {
          restored.push({ id, role: "user", name: senderName, ts, text: turn.content });
          continue;
        }
        const card = buildLiveMessage(
          id,
          undefined,
          "",
          conversationTurnResult(turn, index === turns.length - 1),
          undefined,
          turns[index - 1]?.role === "user" ? turns[index - 1].content : undefined,
        );
        restored.push(card.role === "system" ? card : { ...card, ts });
      }
      setMessageProfiles((current) => ({ ...current, ...profiles }));
      setMessages((current) => [
        ...current.filter((m) => m.role === "system" || resultIds.has(m.id)),
        ...restored,
      ]);
    },
    [chatProfile, resultIds, senderName],
  );

  /** A chat question of this conversation still running on the box (the page
   *  was reloaded meanwhile): shown again and followed to its answer. One that
   *  failed while nobody watched says so once. */
  const resumeChatJobs = useCallback(
    async (threadId: string | null) => {
      if (!drive) return;
      let jobs: BackgroundJob[] | null;
      try {
        jobs = await listChatJobs(drive);
      } catch {
        return;
      }
      for (const job of jobs ?? []) {
        if ((job.conversation_id ?? null) !== threadId) continue;
        const active = job.status === "queued" || job.status === "running";
        const failedUnseen =
          !active && job.status !== "done" && !job.seen_ts && job.status !== "cancelled";
        if (!active && !failedUnseen) continue;
        const questionId = `job-q-${job.job_id}`;
        const answerId = `job-a-${job.job_id}`;
        const when = job.created ? hhmm(new Date(job.created * 1000)) : nowTs();
        const question: Message = {
          id: questionId,
          role: "user",
          name: senderName,
          ts: when,
          text: job.query ?? "",
        };
        const ended = (detail: string | null): Message => ({
          id: answerId,
          role: "ai",
          name: "ViVeSec AI",
          ts: nowTs(),
          kind: "text",
          tone: detail === null ? "normal" : "error",
          text:
            detail === null
              ? tm("The question was stopped.")
              : isChannelDown(detail)
                ? tm(CHANNEL_LOST_TEXT)
                : `${tm("The AI Box did not answer this question.")} (${boxErrorReason(detail)})`,
        });
        // Already on screen (this tab asked it): nothing to put back.
        const shown = (all: Message[]) =>
          all.some(
            (m) =>
              m.id === answerId || ("kind" in m && m.kind === "thinking" && m.jobId === job.job_id),
          );
        if (shown(messagesRef.current)) continue;
        setMessageProfiles((profiles) => ({
          ...profiles,
          [questionId]: chatProfile,
          [answerId]: chatProfile,
        }));
        if (!active) {
          setMessages((all) =>
            shown(all) ? all : [...all, question, ended(job.error || job.status)],
          );
          void markRagJobSeen(job.job_id, drive).catch(() => undefined);
          continue;
        }
        setMessages((all) =>
          shown(all)
            ? all
            : [
                ...all,
                question,
                {
                  id: answerId,
                  role: "ai",
                  name: "ViVeSec AI",
                  ts: when,
                  kind: "thinking",
                  startedAt: (job.started ?? job.created ?? Date.now() / 1000) * 1000,
                  jobId: job.job_id,
                },
              ],
        );
        void followRagJob(job.job_id, drive, (stage) =>
          setMessages((all) =>
            all.map((m) =>
              m.id === answerId && "kind" in m && m.kind === "thinking" ? { ...m, stage } : m,
            ),
          ),
        ).then((res) => {
          const stopped = stoppedJobsRef.current.has(job.job_id);
          const card: Message = res.ok
            ? buildLiveMessage(
                answerId,
                job.action as LiveAction | undefined,
                job.query ?? "",
                res,
                undefined,
                job.query,
              )
            : ended(stopped ? null : res.error || "error");
          setMessages((all) => all.map((m) => (m.id === answerId ? card : m)));
          if (res.ok) void refreshConversations();
        });
      }
    },
    // buildLiveMessage reads only render-time helpers.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [drive, chatProfile, senderName, tm, refreshConversations],
  );

  /** An empty, not yet saved conversation: the box creates its thread with
   *  the first chat question (runLive). */
  const startDraft = useCallback(() => {
    pendingThreadRef.current = null;
    setConversationId(null);
    setConversationDrives([]);
    // E64: a new conversation starts as a chat, without the last selection.
    setOfficeMode("chat");
    setPackFromChat(false);
    setWorkPackOpen(false);
    setWorkPack(EMPTY_PACK);
    setTaskParams([]);
    setTaskSample(null);
    setTaskWithReport(false);
    // Every new conversation is a case of its own: the choice is made again.
    if (purposeCaseNumbering) setPurposeValue((current) => ({ legalBasis: current.legalBasis }));
    showConversation([]);
  }, [showConversation, purposeCaseNumbering]);

  const openConversation = useCallback(
    async (id: string) => {
      setThreadsOpen(false);
      setThreadBusy(true);
      try {
        const conversation = await getConversation(id, threadScope);
        if (!conversation) {
          // Deleted or never visible to this scope: start a new conversation
          // rather than leaving the UI pointing at nothing.
          toast.error(tm("This conversation is no longer available."));
          startDraft();
          void refreshConversations();
          return;
        }
        pendingThreadRef.current = null;
        setConversationId(id);
        // A conversation continues the case it was on; one without a case, none.
        if (purposeCaseNumbering) {
          setPurposeValue((current) =>
            conversation.case_ref
              ? { ...current, caseRef: conversation.case_ref, caseMode: "existing" }
              : { legalBasis: current.legalBasis },
          );
        }
        // The box only continues a thread under the selection it was started with.
        const drives = conversation.drives ?? [];
        setConversationDrives(drives);
        // On a single-drive scope [] and the drive are the same scope.
        if (multiDriveRef.current || drives.length) {
          const choice = choiceOf(drives, activeRootRef.current);
          setScopeChoice(choice);
          persistScopeChoice(choice);
        }
        showConversation(conversation.turns);
        void resumeChatJobs(id);
      } catch (error) {
        toast.error(error instanceof Error ? error.message : tm("The conversation could not be opened."));
      } finally {
        setThreadBusy(false);
      }
    },
    [
      refreshConversations,
      resumeChatJobs,
      showConversation,
      startDraft,
      threadScope,
      tm,
      persistScopeChoice,
      purposeCaseNumbering,
    ],
  );

  function newConversation() {
    setThreadsOpen(false);
    startDraft();
  }

  /** The thread the next chat question belongs to: the open one, or a new one
   *  created now with the current drive selection. Null = the default thread
   *  (no thread support on this box, or the creation failed). */
  function threadForQuestion(): Promise<string | null> {
    if (conversationId !== null || !conversationsSupported) {
      return Promise.resolve(conversationId);
    }
    if (!pendingThreadRef.current) {
      const drives = [...selectedDrives];
      const pending = createConversation({ ...threadScope, drives })
        .then((created) => {
          // Superseded by "New conversation" meanwhile: the question still
          // belongs to the thread made for it, the screen no longer does.
          if (pendingThreadRef.current !== pending) return created.id;
          setConversationId(created.id);
          setConversationDrives(created.drives ?? drives);
          void refreshConversations();
          return created.id;
        })
        .catch((error: unknown) => {
          if (pendingThreadRef.current === pending) pendingThreadRef.current = null;
          toast.error(
            error instanceof Error ? error.message : tm("The conversation could not be started."),
          );
          return null;
        });
      pendingThreadRef.current = pending;
    }
    return pendingThreadRef.current;
  }

  /** A changed drive selection cannot continue the open thread (its history
   *  was built in another scope), so it starts a new conversation. */
  function changeScopeSelection(next: ScopeChoice) {
    rememberScopeChoice(next);
    const effective =
      next.mode === "all"
        ? []
        : next.mode === "pick"
          ? next.drives
          : activeRoot
            ? [activeRoot]
            : [];
    const key = (drives: string[]) => [...drives].sort().join("\u0000");
    if (conversationId !== null && key(effective) !== key(conversationDrives)) {
      startDraft();
      toast.info(tm("The selected drives changed, so a new conversation was started."));
    }
  }

  function toggleScopeDrive(path: string) {
    const next = selectedDrives.includes(path)
      ? selectedDrives.filter((p) => p !== path)
      : [...selectedDrives, path];
    changeScopeSelection(next.length ? choiceOf(next, activeRoot) : { mode: "active", drives: [] });
  }

  async function renameThread(id: string, title: string) {
    setThreadDialog(null);
    if (!title.trim()) return;
    try {
      await renameConversation(id, title.trim(), threadScope);
      await refreshConversations();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : tm("The conversation could not be renamed."));
    }
  }

  async function deleteThread(id: string) {
    setThreadDialog(null);
    try {
      await deleteConversation(id, threadScope);
      if (id === conversationId) startDraft();
      await refreshConversations();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : tm("The conversation could not be deleted."));
    }
  }

  // Load the thread list for the active (drive, profile) and restore the last
  // thread the user had open there — but only if the box still lists it. The
  // remembered id is only written back AFTER this ran, otherwise the initial
  // `conversationId === null` would erase it before it could be read.
  useEffect(() => {
    // After the scope: an old "every drive" thread is not reopened by itself (R-K5).
    if (!drive || boxState !== "online" || scopeFor !== drive) return;
    let cancelled = false;
    const storageKey = appKey(`vivesec_conversation:${chatProfile}:${drive}`);
    // A thread still being created for the previous drive or profile must
    // not be handed to the next question asked here.
    if (restoredRef.current !== storageKey) pendingThreadRef.current = null;
    void refreshConversations()
      .then((list) => {
        if (cancelled) return;
        // Without threads every chat question lives in the one default thread.
        if (!list) {
          void resumeChatJobs(null);
          return;
        }
        if (restoredRef.current !== storageKey) {
          restoredRef.current = storageKey;
          const saved = window.localStorage.getItem(storageKey);
          const reopen = (c: { id: string; drives?: string[] }) =>
            c.id === saved &&
            (scopeDrives.length <= 1 || !!c.drives?.length || scopeChoice.mode === "all");
          if (saved && saved !== "default" && list.some(reopen)) {
            void openConversation(saved);
            return;
          }
        }
        // A thread of the previous drive or profile is not addressable here.
        setConversationId((current) =>
          current !== null && list.some((c) => c.id === current) ? current : null,
        );
      })
      .catch(() => {
        if (!cancelled) setConversationsSupported(false);
      });
    return () => {
      cancelled = true;
    };
    // openConversation/refreshConversations both derive from threadScope.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [drive, boxState, chatProfile, scopeFor]);

  useEffect(() => {
    if (!drive) return;
    const storageKey = appKey(`vivesec_conversation:${chatProfile}:${drive}`);
    if (restoredRef.current !== storageKey) return;
    window.localStorage.setItem(storageKey, conversationId ?? "");
  }, [conversationId, chatProfile, drive]);

  const activeConversation = conversations.find((c) => c.id === conversationId) ?? null;

  /** Opening a finished run is what marks it read — the "new" dot belongs to
   *  the user, not to the hydration that happens in the background. */
  function openJob(jobId: string) {
    setSelectedJobId(jobId);
    setConfirmDeleteJobId(null);
    setBackgroundJobs((jobs) =>
      jobs.map((job) =>
        job.job_id === jobId && !job.seen_ts ? { ...job, seen_ts: Date.now() / 1000 } : job,
      ),
    );
    resultScrollRef.current?.scrollTo({ top: 0 });
    void markRagJobSeen(jobId, drive || undefined).catch(() => {});
  }

  /** Drop a finished run for good: the box removes the stored job, the UI
   *  forgets the hydrated card so a later sync cannot bring it back. */
  async function deleteJob(jobId: string) {
    setConfirmDeleteJobId(null);
    try {
      await deleteRagJob(jobId, drive || undefined);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : tm("The task could not be deleted."));
      return;
    }
    hydratedJobsRef.current.delete(jobId);
    setBackgroundJobs((jobs) => jobs.filter((job) => job.job_id !== jobId));
    setSelectedJobId((current) => (current === jobId ? null : current));
    const messageId = `job-${jobId}`;
    setMessages((all) => all.filter((message) => message.id !== messageId));
    setResultIds((prev) => {
      if (!prev.has(messageId)) return prev;
      const next = new Set(prev);
      next.delete(messageId);
      return next;
    });
  }

  function jobGroupHeading(label: string, count: number) {
    return (
      <div className="px-1 py-2 text-[10px] font-semibold uppercase tracking-wide text-ink/30">
        {label} · {count}
      </div>
    );
  }

  function renderJobRow(job: BackgroundJob) {
    const running = job.status === "queued" || job.status === "running";
    const unseen = needsAttention(job);
    const outcome =
      job.status === "done"
        ? officeOutcomeText(job.task_status, tm, Boolean(job.answered_by))
        : null;
    const status = job.cancel_requested
      ? tm("Cancel requested")
      : job.schedule?.outcome === "skipped"
        ? tm("Did not run: {reason}").replace("{reason}", skipReasonText(job.schedule.reason, tm))
        : job.status === "queued" && job.queue_position
        ? `${tm("Queued")} · ${job.queue_position}`
        : (outcome ??
          (job.status === "interrupted"
            ? interruptedText(job.error, tm)
            : tm(
                job.status === "running"
                  ? "Running"
                  : job.status === "done"
                    ? "Completed"
                    : job.status === "cancelled"
                      ? "Cancelled"
                      : "Failed",
              )));
    const jobStage =
      job.kind === "office_task"
        ? officePhaseText(job.progress_phase, tm)
        : stageLabel(tm, {
            phase: job.progress_phase,
            done: job.progress_done,
            total: job.progress_total,
          });
    // An office task's panel follows the run itself (steps, questions, errors).
    // A scheduled run that failed or was skipped opens to say why (and is marked read).
    const openable = job.status === "done" || job.kind === "office_task" || !!job.schedule_id;
    return (
      <div key={job.job_id} className="flex min-h-12 items-center gap-1 py-1">
        <button
          disabled={!openable}
          onClick={() => openJob(job.job_id)}
          className={`flex min-w-0 flex-1 items-center gap-2 rounded-md px-1 py-1 text-left transition disabled:cursor-default ${
            openable ? "hover:bg-ink/5" : ""
          }`}
        >
          <div className="grid h-7 w-7 shrink-0 place-items-center">
            {running ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin text-brand-soft" />
            ) : job.status === "done" && !outcome ? (
              <Check className="h-3.5 w-3.5 text-brand-soft" />
            ) : (
              <AlertTriangle className="h-3.5 w-3.5 text-amber-700 dark:text-amber-300" />
            )}
          </div>
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-1.5">
              <div className={`truncate text-[12px] ${unseen ? "text-ink" : "text-ink/80"}`}>
                {officeJobLabel(job, tm) || tm("Background task")}
              </div>
              {job.schedule_id && (
                <span className="shrink-0 rounded-full border border-ink/15 px-1.5 text-[9.5px] uppercase tracking-wide text-ink/50">
                  {tm("Scheduled")}
                </span>
              )}
              {unseen && (
                <span
                  className="h-1.5 w-1.5 shrink-0 rounded-full"
                  style={{ backgroundColor: ACCENT }}
                  title={tm("new")}
                />
              )}
            </div>
            <div className="text-[10.5px] text-ink/40">{status}</div>
            {job.case_ref && (
              <div className="truncate text-[10px] text-ink/45">
                {tm("Case number")}: {job.case_ref}
              </div>
            )}
            {job.schedule && job.schedule.outcome !== "skipped" && !running && (
              <div className="text-[10px] text-ink/40">
                {scheduleOutcomeText(
                  job.schedule,
                  tm,
                  job.schedule.path ? job.schedule.path.split("/").slice(-2).join("/") : undefined,
                )}
              </div>
            )}
            {running && job.kind === "office_task" && !job.cancel_requested && (
              <div className="text-[10px] text-ink/40">{estimateText(job.estimate, tm)}</div>
            )}
            {job.status === "running" && jobStage && (
              <div className="text-[10px] text-brand-soft/60">{jobStage}</div>
            )}
            {job.status === "running" && !job.progress_phase && (job.progress_tokens ?? 0) > 0 && (
              <div className="text-[10px] text-brand-soft/60">
                {job.progress_tokens} {tm("tokens")} · {job.progress_chars ?? 0} {tm("chars")}
              </div>
            )}
          </div>
          {openable && (
            <span className="flex shrink-0 items-center gap-1 text-[10.5px] text-ink/35">
              {tm("Open")}
              <ChevronRight className="h-3.5 w-3.5" />
            </span>
          )}
        </button>
        {running && !job.cancel_requested && (
          <button
            onClick={() => void cancelBackgroundJob(job.job_id)}
            className="grid h-7 w-7 shrink-0 place-items-center rounded-md text-ink/45 hover:bg-ink/10 hover:text-ink"
            title={tm("Cancel job")}
          >
            <X className="h-3.5 w-3.5" />
          </button>
        )}
        {!running &&
          job.status !== "done" &&
          job.action === "analyze" &&
          (job.file_count ?? 0) > 0 &&
          confirmDeleteJobId !== job.job_id && (
            <button
              onClick={() => resumeAnalysis(job)}
              disabled={liveBusy || boxState !== "online"}
              className="grid h-7 w-7 shrink-0 place-items-center rounded-md text-ink/45 hover:bg-ink/10 hover:text-ink disabled:opacity-40"
              title={`${tm("Resume analysis")} — ${tm("Continues the analysis; the parts already read are not read again")}`}
            >
              <RotateCcw className="h-3.5 w-3.5" />
            </button>
          )}
        {!running &&
          (confirmDeleteJobId === job.job_id ? (
            <span className="flex shrink-0 items-center gap-1">
              <button
                onClick={() => void deleteJob(job.job_id)}
                className="rounded-md border border-rose-400/40 bg-rose-500/15 px-2 py-1 text-[10.5px] font-semibold text-rose-800 dark:text-rose-100 transition hover:bg-rose-500/25"
              >
                {tm("Delete")}
              </button>
              <button
                onClick={() => setConfirmDeleteJobId(null)}
                className="rounded-md px-1.5 py-1 text-[10.5px] text-ink/50 transition hover:bg-ink/10 hover:text-ink"
              >
                {tm("Cancel")}
              </button>
            </span>
          ) : (
            <button
              onClick={() => setConfirmDeleteJobId(job.job_id)}
              className="grid h-7 w-7 shrink-0 place-items-center rounded-md text-ink/35 transition hover:bg-ink/10 hover:text-rose-800 dark:hover:text-rose-200"
              title={tm("Delete task")}
              aria-label={tm("Delete task")}
            >
              <Trash2 className="h-3.5 w-3.5" />
            </button>
          ))}
      </div>
    );
  }

  async function cancelBackgroundJob(jobId: string) {    try {
      const response = await cancelRagJob(jobId, drive || undefined);
      setBackgroundJobs((jobs) =>
        jobs.map((job) =>
          job.job_id === jobId
            ? {
                ...job,
                status: response.cancel_requested ? "running" : "cancelled",
                cancel_requested: Boolean(response.cancel_requested),
              }
            : job,
        ),
      );
    } catch (error) {
      toast.error(error instanceof Error ? error.message : tm("The job could not be cancelled."));
    }
  }

  /** Citations and filename hits can point at any file in the drive, not just
   *  the folder on screen; fall back to what the path itself tells us. */
  function resolveFile(path: string): DriveFile {
    const known = fileIndexRef.current.get(path);
    if (known) return known;
    const rootSlash = (drive || "").replace(/\/+$/, "") + "/";
    const base = path.split("/").pop() ?? path;
    // A structured record (E29) is named "<title> (<hash>)": show the title.
    const name = path.includes("/~records/") ? base.replace(/ \([0-9a-f]{12}\)$/, "") : base;
    return toDriveFile({ path, name, size: null, mtime: null }, rootSlash);
  }

  function openFile(id: string) {
    const f = resolveFile(id);
    setDriveOpen(true);
    setPreviewFile(f);
    setPreviewCitation(null);
    setViewerMode("side");
    setHighlightedFileId(f.id);
    setTimeout(() => setHighlightedFileId(null), 2200);
  }

  /** R-Kö3: a saved file in the file panel: its folder listed, the file previewed. */
  function revealFile(path: string) {
    if (!analyst) openBrowseFolder(path.slice(0, Math.max(0, path.lastIndexOf("/"))));
    openFile(path);
  }

  async function runLive(v: string, extras?: LiveExtras, pane: "chat" | "results" = "chat") {
    // The adapter routes quick actions from an explicit payload action or a
    // typed "#action" prefix (adapter/service.py parse_action) — the UI's "/"
    // commands must be translated, otherwise the structured task instruction
    // (F1-F7) is lost and every command degrades to a plain question.
    const { cmd, rest } = quickActions ? splitCommand(v) : { cmd: null, rest: v };
    const action = extras?.action ?? (cmd ? LIVE_ACTIONS[cmd] : undefined);
    // The dialog answers that describe WHAT to produce belong in the question;
    // audience/purpose only shape tone and travel as adapter PARAMETERS. The
    // picked file names go in too: the adapter filters retrieved contexts on
    // them, but only naming them makes the retrieval surface those files.
    // #analyze is the exception: it reads the named file whole, so repeating
    // the name as a retrieval hint would only clutter the question.
    const sourceHint =
      extras?.files?.length && action !== "analyze"
        ? `based on ${extras.files.map((f) => f.split("/").pop()).join(", ")}`
        : "";
    const brief = [rest, extras?.situation, extras?.extra, sourceHint].filter(Boolean).join(" — ");
    // Bare "/summary" -> send the "#summary" prefix form so the adapter applies
    // its own retrieval seed (_BARE_QUERY); with an explicit action an empty
    // query would be rejected (400).
    const query = action ? brief || `#${action}` : cmd ? brief || cmd.slice(1) : v;
    const label = cmd ? (rest ? `${cmd} ${rest}` : cmd).slice(0, 90) : v.slice(0, 80);
    // Quick actions are standalone commands and keep using the default
    // thread; only chat turns belong to the conversation on screen.
    const threadId = pane === "chat" && !action ? await threadForQuestion() : null;
    const requestData = {
      query,
      profile: action || pane === "results" ? "grounded" as const : chatProfile,
      lang,
      action: brief ? action : undefined,
      drive: drive || undefined,
      audience: extras?.audience || undefined,
      purpose: extras?.purpose || undefined,
      coverage: extras?.coverage || undefined,
      report_type: extras?.reportType || undefined,
      aspect: extras?.aspect || undefined,
      keywords: extras?.keywords || undefined,
      outcome: extras?.outcome || undefined,
      situation: extras?.situation || undefined,
      extra: extras?.extra || undefined,
      files: extras?.files?.length ? extras.files : undefined,
      drives: selectedDrives.length ? selectedDrives : undefined,
      conversationId: threadId ?? undefined,
      officeMode: extras?.officeMode,
      suggest: extras?.suggest,
    };
    if (pane === "results" && jobsSupported === true) {
      try {
        const submitted = await submitRagJob({ data: requestData });
        setBackgroundJobs((jobs) => [
          {
            job_id: submitted.jobId,
            status: submitted.status,
            action,
            query: label,
            created: Date.now() / 1000,
            queue_position: submitted.queuePosition,
          },
          ...jobs.filter((job) => job.job_id !== submitted.jobId),
        ]);
        setMobilePane("results");
      } catch (error) {
        toast.error(error instanceof Error ? error.message : tm("The job could not be started."));
      }
      return;
    }
    const loadingId = uid();
    setMessageProfiles((profiles) => ({ ...profiles, [loadingId]: chatProfile }));
    if (pane === "results") markResult(loadingId);
    setLiveBusy(true);
    setMessages((m) => [
      ...m,
      {
        id: loadingId,
        role: "ai",
        name: "ViVeSec AI",
        ts: nowTs(),
        kind: "thinking",
        startedAt: Date.now(),
      },
    ]);
    let jobId: string | null = null;
    try {
      // The answer is waited for here however long it takes: the job list only
      // holds jobs started there, so a question handed over would vanish.
      const res = await askRag({
        data: requestData,
        untilDone: true,
        onSubmitted: (id) => {
          jobId = id;
          setMessages((all) =>
            all.map((m) =>
              m.id === loadingId && "kind" in m && m.kind === "thinking" ? { ...m, jobId: id } : m,
            ),
          );
        },
        onProgress: (stage) =>
          setMessages((all) =>
            all.map((m) =>
              m.id === loadingId && "kind" in m && m.kind === "thinking" ? { ...m, stage } : m,
            ),
          ),
      });
      if (!res.ok) throw new Error(res.error || "adapter error");
      const term = cmd ? rest : v;
      const fileHits = action === "search" && term ? await searchFileNames(term) : undefined;
      const full = buildLiveMessage(loadingId, action, label, res, fileHits, query);
      setMessages((all) => all.map((m) => (m.id === loadingId ? full : m)));
      // The turn may have created or re-titled the thread on the box. The
      // model-made title lands a few seconds after the answer, hence the
      // second look.
      if (pane === "chat" && conversationsSupported) {
        void refreshConversations();
        window.setTimeout(() => void refreshConversations(), 5_000);
      }
    } catch (err) {
      // No mock fallback: the failure is shown as a failure.
      const detail = err instanceof Error ? err.message : "error";
      const stopped = jobId !== null && stoppedJobsRef.current.has(jobId);
      // The box asked for the purpose, or refused the one given (its setting
      // changed under the tab): ask again, with the value to correct.
      if (/purpose_(required|invalid)|case_numbering_off/.test(detail)) {
        // The box no longer numbers cases (its setting changed): drop a new-case choice.
        if (/case_numbering_off/.test(detail)) {
          setPurposeValue((c) => ({ legalBasis: c.legalBasis }));
        }
        setPurposeDialog(true);
      }
      // The thread vanished or belongs to another selection: the next question
      // starts a new one instead of failing the same way again.
      if (threadId && /unknown conversation_id|conversation_scope_mismatch/.test(detail)) {
        pendingThreadRef.current = null;
        setConversationId(null);
        setConversationDrives([]);
        void refreshConversations();
      }
      // No room: the box gets no drive for this user, which is not a box fault.
      const noRoomError = NO_ROOM_ERROR.test(detail);
      const noDriveError = NO_DRIVE_ERROR.test(detail);
      // The frame socket's channel is gone: the call never reached the box.
      const channelError = isChannelDown(detail);
      const roomText = tm(noDriveError ? NO_DRIVE_TEXT : NO_ROOM_TEXT);
      const boxReason = boxErrorReason(detail);
      setMessages((all) =>
        all.map((m) =>
          m.id === loadingId
            ? {
                id: loadingId,
                role: "ai",
                name: "ViVeSec AI",
                ts: nowTs(),
                kind: "text",
                tone: stopped ? ("normal" as const) : ("error" as const),
                text: stopped
                  ? tm("The question was stopped.")
                  : channelError
                    ? tm(CHANNEL_LOST_TEXT)
                    : noRoomError || noDriveError
                    ? roomText
                    : /\bbox_shutting_down\b/.test(detail)
                      ? tm(shutdownSourceText())
                      : `${tm("The AI Box did not answer this question.")} (${boxReason})`,
                // The box kept the parts it read; running it again continues there.
                ...(action === "analyze" && pane === "chat" && extras?.files?.[0]
                  ? { retryAnalyze: extras.files[0] }
                  : {}),
              }
            : m,
        ),
      );
      if (noDriveError) {
        setNoDrive(true);
      } else if (noRoomError) {
        setNoRoom(true);
      } else if (!stopped) {
        toast.error(tm(channelError ? CHANNEL_LOST_TEXT : "The AI Box did not answer this question."));
        void probeBox();
      }
    } finally {
      setLiveBusy(false);
    }
  }

  /** Stops a chat question on the box; its poll then ends as cancelled. */
  async function stopChatJob(jobId: string) {
    stoppedJobsRef.current.add(jobId);
    setMessages((all) =>
      all.map((m) =>
        "kind" in m && m.kind === "thinking" && m.jobId === jobId ? { ...m, stopping: true } : m,
      ),
    );
    try {
      await cancelRagJob(jobId, drive || undefined);
    } catch (error) {
      stoppedJobsRef.current.delete(jobId);
      setMessages((all) =>
        all.map((m) =>
          "kind" in m && m.kind === "thinking" && m.jobId === jobId ? { ...m, stopping: false } : m,
        ),
      );
      toast.error(error instanceof Error ? error.message : tm("The job could not be cancelled."));
    }
  }

  function handleSend() {
    sendText(input.trim());
  }

  /** E10a: a stopped background analysis, sent again as it was; the box skips
   *  the parts the stopped run already read. */
  function resumeAnalysis(job: BackgroundJob) {
    if (purposeMissing) {
      setPurposeDialog(true);
      return;
    }
    if (boxState !== "online" || liveBusy || !job.file_count) return;
    void getRagJob(job.job_id, drive)
      .then(({ job: full }) => {
        if (!full.files?.length) return;
        void runLive(job.query ?? "", { files: full.files, action: "analyze" }, "results");
      })
      .catch(() => undefined);
  }

  /** E10a from a cited document: the whole file, read and analysed in full. */
  function analyzeCited(path: string) {
    if (purposeMissing) {
      setPurposeDialog(true);
      return;
    }
    if (boxState !== "online") {
      toast.error(noAnswerText);
      return;
    }
    if (liveBusy) return;
    const text = `${tm("Full analysis of the file")}: ${path.split("/").pop() ?? path}`;
    pushUser(text);
    void runLive(text, { files: [path], action: "analyze" });
  }

  /** One submit path for typed and spoken input alike: a dictated question is
   *  routed, grounded and cited exactly like a typed one. */
  function sendText(v: string) {
    if (!v) return;
    if (purposeMissing) {
      setPurposeDialog(true);
      return;
    }
    if (boxState !== "online") {
      toast.error(noAnswerText);
      return;
    }
    setInput("");
    setShowSlash(false);
    pushUser(v);

    // E30 R-M3: in task mode the message is a task: on the work pack when one
    // is chosen (A8), else on the files the box proposes (A8b).
    if (officeOn && officeMode === "task") {
      if (packSize(workPack) > 0) void runOfficeTask(v);
      else void runLive(v, { officeMode: "task" });
      return;
    }

    const { cmd, rest } = quickActions ? splitCommand(v) : { cmd: null, rest: v };
    // /data is UI-side: platform telemetry, not a corpus answer.
    if (cmd === "/data") {
      runData();
      return;
    }
    // F1/F3/F5 open the guided dialog before the model runs.
    const wk = cmd ? WIZARD_OF[cmd] : undefined;
    if (wk) {
      startWizard(wk, rest, "chat");
      return;
    }
    // Chat mode: the answer always comes; a task-like request is only offered.
    // The other quick actions stay off here; a presentation request gets the deck.
    if (officeOn && asksForPresentation(v)) {
      void runLive(v, { action: "presentation" });
      return;
    }
    void runLive(v, officeOn ? { officeMode: "chat" } : undefined);
  }

  /* ---------- E30 office agent ----------
     A task reads a work pack in full; the box checks every path, the scope and
     the parameters, runs the task as a job and keeps its draft. The chat holds
     a card that follows the job; the results column holds its panel. */
  function officeStarted(sub: OfficeTaskSubmission, query: string, extra?: Partial<BackgroundJob>) {
    pushAi({
      id: uid(),
      role: "ai",
      name: "ViVeSec AI",
      ts: nowTs(),
      kind: "office_task",
      jobId: sub.jobId,
    });
    officeContinued(sub, query, extra);
  }

  /** List the task's job at once (the next sync fills in the rest) and open it. */
  function officeContinued(
    sub: OfficeTaskSubmission,
    query: string,
    extra?: Partial<BackgroundJob>,
  ) {
    const started: BackgroundJob = {
      ...extra,
      job_id: sub.jobId,
      status: sub.status,
      kind: "office_task",
      query,
      created: Date.now() / 1000,
      queue_position: sub.queuePosition,
    };
    startedTasksRef.current.set(sub.jobId, started);
    setBackgroundJobs((jobs) =>
      jobs.some((job) => job.job_id === sub.jobId) ? jobs : [started, ...jobs],
    );
    openJob(sub.jobId);
    setMobilePane("results");
  }

  async function runOfficeTask(v: string, choice?: OfficeRunChoice) {
    // The sample is never data: it leaves the files the task reads (the box
    // also skips it wherever it is named).
    const samplePath = taskSample?.kind === "path" ? taskSample.path : null;
    const dataFiles = workPack.files.filter((path) => path !== samplePath);
    if (samplePath && !dataFiles.length && !workPack.folders.length) {
      toast.error(tm("Choose at least one data file besides the sample."));
      return;
    }
    setLiveBusy(true);
    try {
      const threadId = await threadForQuestion();
      const sub = await submitOfficeTask({
        query: v,
        folders: workPack.folders,
        files: dataFiles,
        params: paramsDict(taskParams),
        lang,
        drive: drive || undefined,
        drives: packDrives(
          workPack,
          selectedDrives,
          scopeDrives.map((d) => d.path),
        ),
        conversationId: threadId ?? undefined,
        profile: chatProfile,
        sample: sampleParam(taskSample),
        withReport: taskSample ? taskWithReport : undefined,
        ...choice,
      });
      officeStarted(sub, v);
      setWorkPack(EMPTY_PACK);
      setPackLimit(null);
      resetTaskRole();
      setWorkPackOpen(false);
      setPackFromChat(false);
    } catch (err) {
      // The work pack stays in the composer, to be corrected and sent again.
      if (isPurposeError(err)) setPurposeDialog(true);
      if (NO_ROOM_ERROR.test(err instanceof Error ? err.message : "")) setNoRoom(true);
      const coverage = refusedCoverage(err);
      setPackLimit(coverage ? { query: v, coverage } : null);
      pushAi({
        id: uid(),
        role: "ai",
        name: "ViVeSec AI",
        ts: nowTs(),
        kind: "text",
        tone: "error",
        text: officeErrorText(err, tm, drive),
      });
    } finally {
      setLiveBusy(false);
    }
  }

  const officeContext: OfficeContextValue = {
    enabled: officeOn,
    drive,
    drives: selectedDrives.length ? selectedDrives : undefined,
    lang,
    conversationId,
    profile: chatProfile,
    onStarted: (sub, query) => officeStarted(sub, query),
    onContinued: (sub, query, title, continues) => {
      // The answered run leaves the list at once, not at the next sync.
      if (continues) {
        setBackgroundJobs((jobs) =>
          jobs.map((job) => (job.job_id === continues ? { ...job, answered_by: sub.jobId } : job)),
        );
      }
      officeContinued(sub, query, { title });
    },
    onRefined: (sub, query, title, refines) => {
      pushUser(query);
      officeStarted(sub, query, { title, refines });
    },
    onProposal: (proposal, sample) =>
      pushAi({
        id: uid(),
        role: "ai",
        name: "ViVeSec AI",
        ts: nowTs(),
        kind: "office_proposal",
        proposal,
        sample,
      }),
    onDismissed: (query) => {
      if (boxState !== "online" || liveBusy) return;
      void runLive(query, { suggest: false });
    },
    openTask: (jobId) => {
      openJob(jobId);
      setMobilePane("results");
    },
    openWorkPack: (query) => {
      if (officeMode === "chat") setPackFromChat(true);
      setOfficeMode("task");
      setWorkPackOpen(true);
      putInComposer(query);
    },
    onPurpose: () => setPurposeDialog(true),
  };

  /* ---------- Quick actions (results column) ----------
     A quick action produces a deliverable, so it runs — and lands — in the
     results column instead of the conversation. */
  function launchAction(cmd: SlashCmd) {
    if (boxState !== "online") {
      toast.error(noAnswerText);
      return;
    }
    if (liveBusy || wizard) return;
    setMobilePane("results");
    if (cmd === "/data") {
      runData("results");
      return;
    }
    setPendingAction(cmd);
    setActionBrief("");
  }

  function submitAction() {
    const cmd = pendingAction;
    if (!cmd) return;
    const brief = actionBrief.trim();
    if (cmd === "/search" && !brief) return;
    setPendingAction(null);
    setActionBrief("");
    const wk = WIZARD_OF[cmd];
    if (wk) {
      startWizard(wk, brief, "results");
      return;
    }
    void runLive(brief ? `${cmd} ${brief}` : cmd, undefined, "results");
  }

  /* ---------- Voice mode (spoken question in, answer read back) ----------
     Recognition runs on the box (adapter /ui/stt); the browser's own
     SpeechRecognition is not used because it uploads audio to a cloud service,
     which this appliance exists to avoid. */
  const voice = useVoice({
    boxStt: voiceCaps.stt,
    boxTts: voiceCaps.tts,
    lang,
    onTranscript: (text) => {
      if (wizard) {
        // Mid-dialog the answer belongs to the wizard, not to a new question.
        setInput(text);
        textareaRef.current?.focus();
        return;
      }
      sendText(text);
    },
    onError: (message) => toast.error(tm(message)),
  });

  /** Read the most recent AI answer out loud. */
  const lastSpeakable = useMemo(() => {
    for (let index = chatMessages.length - 1; index >= 0; index--) {
      const m = chatMessages[index] as Message & { kind?: string; text?: string; body?: string; raw?: string };
      if (m.role !== "ai") continue;
      const body = speakableText(splitAuditFooter(m.raw ?? m.text ?? m.body ?? "").body);
      if (body.trim()) return body;
    }
    return "";
  }, [chatMessages]);

  /* ---------- Guided dialog (spec F1/F3/F5) ---------- */
  const [wizard, setWizard] = useState<WizardState | null>(null);
  const wizardSteps = wizard ? stepsFor(wizard.kind, wizard.brief) : [];
  const wizardStep: WizardStep | null = wizard ? wizardSteps[wizard.stepIndex] : null;

  function askWizard(kind: WizardKind, step: WizardStep) {
    pushAi({
      id: uid(),
      role: "ai",
      name: "ViVeSec AI",
      ts: nowTs(),
      kind: "text",
      text: tm(wizardQuestion(kind, step)),
    });
  }

  function startWizard(kind: WizardKind, brief: string, pane: "chat" | "results") {
    setWizard({
      kind,
      brief,
      pane,
      stepIndex: 0,
      audience: "",
      purpose: "",
      files: [],
      extra: "",
      situation: "",
      subject: "",
      coverage: "",
      reportType: "",
      aspect: "",
      keywords: "",
    });
    if (pane === "chat") askWizard(kind, stepsFor(kind, brief)[0]);
  }

  /** Record one dialog answer and move on; the last step fires the request. */
  function answerWizard(patch: Partial<WizardState>, echo: string) {
    if (!wizard) return;
    const next = { ...wizard, ...patch };
    if (next.pane === "chat") pushUser(echo);
    const steps = stepsFor(next.kind, next.brief);
    if (next.stepIndex + 1 < steps.length) {
      setWizard({ ...next, stepIndex: next.stepIndex + 1 });
      if (next.pane === "chat") askWizard(next.kind, steps[next.stepIndex + 1]);
      return;
    }
    setWizard(null);
    // The "subject" answer is the query itself, not a framing parameter.
    const brief = next.brief.trim() || next.subject.trim();
    void runLive(
      `${WIZARD_CMD[next.kind]} ${brief}`.trim(),
      {
        audience: next.audience,
        purpose: next.purpose,
        files: next.files,
        extra: next.extra,
        situation: next.situation,
        coverage: next.coverage,
        reportType: next.reportType,
        aspect: next.aspect,
        keywords: next.keywords,
      },
      next.pane,
    );
  }

  function cancelWizard() {
    const pane = wizard?.pane;
    setWizard(null);
    if (pane === "chat") {
      pushAi({
        id: uid(),
        role: "ai",
        name: "ViVeSec AI",
        ts: nowTs(),
        kind: "text",
        text: tm("Cancelled."),
      });
    }
  }

  /* ---------- Deck mutations ---------- */
  function updateDeck(
    deckId: string,
    updater: (d: Extract<Message, { kind: "deck" }>) => Extract<Message, { kind: "deck" }>,
  ) {
    setMessages((all) =>
      all.map((m) => (m.id === deckId && (m as any).kind === "deck" ? updater(m as any) : m)),
    );
  }
  function updateSlide(deckId: string, slideId: string, patch: Partial<Slide>) {
    updateDeck(deckId, (d) => ({
      ...d,
      edited: true,
      slides: d.slides.map((s) => (s.id === slideId ? { ...s, ...patch } : s)),
    }));
  }

  /** Manual editing (spec F1/F3/F5): the edited card replaces what gets saved. */
  function patchMessage(id: string, patch: Record<string, unknown>) {
    setMessages((all) =>
      all.map((m) => (m.id === id ? ({ ...m, ...patch, edited: true } as Message) : m)),
    );
  }

  /* ---------- Action item toggle ---------- */
  function toggleAction(msgId: string, actionId: string) {
    setMessages((all) =>
      all.map((m) => {
        if (m.id !== msgId || (m as any).kind !== "summary") return m;
        const sm = m as Extract<Message, { kind: "summary" }>;
        return {
          ...sm,
          actions: sm.actions.map((a) => (a.id === actionId ? { ...a, done: !a.done } : a)),
        };
      }),
    );
  }

  /* ---------- Citation click ---------- */
  function openCitation(c: Citation, siblings?: Citation[]) {
    if (c.origin) return; // the company profile is not a file to open
    const f = resolveFile(c.fileId);
    setDriveOpen(true);
    setHighlightedFileId(f.id);
    setPreviewFile(f);
    setPreviewCitation(c);
    siblings = siblings?.filter((s) => !s.origin);
    if (siblings && siblings.length) {
      setViewerCitations(siblings);
      setViewerIndex(
        Math.max(
          0,
          siblings.findIndex(
            (s) => s === c || (s.fileId === c.fileId && s.page === c.page && s.label === c.label),
          ),
        ),
      );
    } else {
      setViewerCitations([c]);
      setViewerIndex(0);
    }
    setViewerMode("split");
    setTimeout(() => setHighlightedFileId(null), 2200);
  }

  function goMatch(delta: 1 | -1) {
    if (viewerCitations.length < 2) return;
    const next = (viewerIndex + delta + viewerCitations.length) % viewerCitations.length;
    const c = viewerCitations[next];
    setViewerIndex(next);
    setPreviewCitation(c);
    setPreviewFile(resolveFile(c.fileId));
  }

  /** "Analyze with AI": the adapter's #analyze action reads the WHOLE file
   *  (adapter/service.py -> /rag/document_context), so the analysis covers the
   *  document end to end instead of the passages a search happened to rank. */
  function analyzeDocument(f: DriveFile) {
    if (boxState !== "online") {
      toast.error(noAnswerText);
      return;
    }
    if (liveBusy || wizard) return;
    setPreviewFile(f);
    setPreviewCitation(null);
    markResult(pushUser(`/analyze ${f.name}`));
    // f.id is the drive-absolute path — the adapter resolves the document by it.
    void runLive(`/analyze ${f.name}`, { files: [f.id] }, "results");
  }

  /* ---------- Drive listing: folder contents, or drive-wide search hits ---- */
  const filteredFiles = searchHits ?? files;

  /* ---------- Render ---------- */
  return (
    <AppContexts
      drive={drive}
      driveScope={driveScope}
      openGraph={openInvestigationGraph}
      openTasks={() => {
        setSelectedJobId(null);
        setMobilePane("results");
      }}
      office={officeContext}
      conversationTitle={
        (() => {
          const current = conversationId
            ? conversations.find((c) => c.id === conversationId)
            : undefined;
          // The fallback title is the question's own start: not a name for a file.
          return current?.title_source === "fallback" ? undefined : current?.title;
        })()
      }
      reveal={revealFile}
    >
      {/* One viewport, no page scroll: only the message list scrolls, so the
        composer and the quick actions stay put. dvh so the mobile URL bar
        cannot push the composer off-screen. */}
      <div
        className="flex w-full flex-col overflow-hidden text-foreground"
        style={{
          height: "100dvh",
          backgroundColor: BG,
          fontFamily: "Arial, 'Liberation Sans', 'Nimbus Sans', Helvetica, sans-serif",
        }}
      >
        {/* Header. Its menus open into the area below, so while one is open
          the header is lifted above the relationship view (z-[60]); only
          then, because the mobile drawers are meant to cover it. */}
        <header
          className="z-30 shrink-0 border-b border-ink/5 has-[[aria-expanded=true]]:z-[65]"
          style={{ backgroundColor: "var(--header)" }}
        >
          <div className="flex items-center gap-3 px-4 py-2">
            <BrandLogo />
            {/* Kept apart from the logo: the guide forbids any text (or a "BOX"
                suffix) set against it. */}
            <div className="hidden min-w-0 border-l border-ink/10 pl-3 sm:block">
              <div className="flex items-center gap-1.5 text-[11px] text-ink/60">
                <Lock className="h-3 w-3" />
                <span className="truncate">{t.localSecure}</span>
                <CircleDot className="ml-1 h-2.5 w-2.5" style={{ color: ACCENT_TEXT }} />
              </div>
            </div>
            <div className="ml-auto flex items-center gap-2">
              {!officeApp && graphAvailable === true && (
                <button
                  onClick={() => setGraphOpen((v) => !v)}
                  className="inline-flex shrink-0 items-center gap-2 whitespace-nowrap rounded-full border border-ink/10 bg-ink/5 px-3 py-1.5 text-xs text-ink/80 hover:bg-ink/10 transition"
                  style={graphOpen ? { borderColor: `${ACCENT}88` } : undefined}
                >
                  <Network className="h-3.5 w-3.5" />
                  <span className="hidden sm:inline">{graphLabel}</span>
                </button>
              )}
              {driveChoosable && (scopeDrives.length > 1 || scopeProbed) && (
                <ActiveDrivePicker
                  drives={scopeDrives}
                  active={activeRoot}
                  busy={drivePicking}
                  probed={scopeProbed}
                  onChoose={(path) => void chooseDrive(path)}
                />
              )}
              {storeAvailable && (
                <button
                  onClick={() => setStoreOpen(true)}
                  className="inline-flex shrink-0 items-center gap-2 whitespace-nowrap rounded-full border border-ink/10 bg-ink/5 px-3 py-1.5 text-xs text-ink/80 hover:bg-ink/10 transition"
                  style={storeOpen ? { borderColor: `${ACCENT}88` } : undefined}
                >
                  <FolderOpen className="h-3.5 w-3.5" />
                  <span className="hidden sm:inline">{tm("Documents")}</span>
                </button>
              )}
              {!analyst && (
                <button
                  onClick={() => {
                    // Beside the relationships there is no drive column: go back to it.
                    if (graphOpen) {
                      setGraphOpen(false);
                      setDriveOpen(true);
                    } else setDriveOpen((v) => !v);
                  }}
                  className="hidden md:inline-flex items-center gap-2 rounded-full border border-ink/10 bg-ink/5 px-3 py-1.5 text-xs text-ink/80 hover:bg-ink/10 transition"
                >
                  <Laptop className="h-3.5 w-3.5" />{" "}
                  {driveOpen && !graphOpen ? t.hideDrive : t.browseDrive}
                </button>
              )}
              {/* AI Box connection state. There is no offline answer mode: when
                the box is unreachable the composer is blocked instead of
                showing anything the box did not produce. */}
              <button
                onClick={() => (channelLost ? reloadKeepingDraft(input) : void probeBox())}
                disabled={boxState === "probing" && !channelLost}
                title={
                  channelLost
                    ? tm("Connection to the ViVeSec page lost — click to reload")
                    : boxState === "online"
                      ? boxShutdown
                        ? tm(shutdownSourceText(boxShutdown))
                        : `${tm("Connected to the AI Box")}${boxDetail ? ` · ${boxDetail}` : ""}`
                      : `${tm("AI Box unreachable — click to retry")}${boxDetail ? ` · ${boxDetail}` : ""}`
                }
                className={`inline-flex shrink-0 items-center gap-2 whitespace-nowrap rounded-full border px-3 py-1.5 text-xs transition disabled:opacity-60 ${boxOk ? "text-ink" : "text-rose-800/90 dark:text-rose-200/90 hover:bg-rose-400/15"}`}
                style={
                  boxOk
                    ? { backgroundColor: `${ACCENT}15`, borderColor: `${ACCENT}55` }
                    : {
                        backgroundColor: "rgba(244,63,94,0.12)",
                        borderColor: "rgba(244,63,94,0.45)",
                      }
                }
              >
                <Sparkles
                  className="h-3.5 w-3.5"
                  style={{ color: boxOk ? ACCENT_TEXT : DANGER_TEXT }}
                />
                <span className="hidden sm:inline">
                  {channelLost
                    ? tm("Connection lost")
                    : boxState === "online"
                      ? boxShutdown
                        ? tm(
                            boxShutdown.action === "reboot"
                              ? "AI Box restarting"
                              : "AI Box shutting down",
                          )
                        : tm("AI Box connected")
                      : boxState === "probing"
                        ? tm("Connecting…")
                        : tm("AI Box offline")}
                </span>
                <CircleDot
                  className="h-2.5 w-2.5"
                  style={{ color: boxOk ? ACCENT_TEXT : DANGER_TEXT }}
                />
              </button>
              <AppSwitcher />
              <AccountMenu />
              <PreferencesMenu />
            </div>
          </div>
        </header>
        {boxState === "online" && <UserProfileNudge />}

        <div className="flex w-full min-h-0 flex-1 gap-0">
          {/* Chat | Results | Drive-or-preview */}
          <div className="relative flex min-w-0 flex-1">
            {/* Chat column — no upload path: files reach the corpus from the
              ViVeSecBox, never from here. */}
            <main
              className={`h-full min-w-0 flex-1 basis-0 flex-col transition-all duration-500 ${
                mobilePane === "chat" && !graphOpen ? "flex" : "hidden"
              } ${
                previewFile && viewerMode === "split" && !graphOpen
                  ? "lg:hidden"
                  : `lg:order-3 lg:flex lg:border-l lg:border-ink/5${
                      // Beside the relationships the chat keeps a narrow column.
                      graphOpen ? " lg:w-[26rem] lg:flex-none" : ""
                    }`
              }`}
            >
              {/* Pinned chat header strip */}
              <div className="relative flex flex-wrap items-center gap-2 border-b border-ink/5 px-4 py-2.5">
                <div className="hidden xl:block text-xs text-ink/55">
                  {tm("Encrypted channel · Edge inference only")}
                </div>
                {purposeConfig.mode !== "off" && (
                  <button
                    type="button"
                    onClick={() => setPurposeDialog(true)}
                    className={`inline-flex min-h-8 max-w-[16rem] shrink-0 items-center gap-1.5 rounded-md border px-2 text-[11px] transition hover:bg-ink/10 ${purposeMissing ? "border-amber-300/50 text-amber-800 dark:text-amber-100" : "border-ink/10 text-ink/70"}`}
                    title={tm("Purpose of the queries")}
                  >
                    <Scale className="h-3.5 w-3.5 shrink-0" style={{ color: ACCENT_TEXT }} />
                    <span className="truncate">
                      {purposeLabel || tm(purposeAction(purposeConfig))}
                    </span>
                  </button>
                )}
                {conversationsSupported && (
                  <div ref={threadsRef} className="relative flex shrink-0 items-center gap-1">
                    <button
                      type="button"
                      onClick={() => setThreadsOpen((v) => !v)}
                      disabled={threadBusy || boxState !== "online"}
                      aria-expanded={threadsOpen}
                      className="inline-flex min-h-8 max-w-[15rem] items-center gap-1.5 rounded-md border border-ink/10 px-2 text-[11px] text-ink/70 transition hover:bg-ink/10 disabled:opacity-50"
                      title={tm("Conversations")}
                    >
                      <List className="h-3.5 w-3.5 shrink-0" style={{ color: ACCENT_TEXT }} />
                      <span className="truncate">
                        {activeConversation?.title ||
                          tm(
                            conversationId === "default"
                              ? "Earlier ongoing conversation"
                              : activeConversation && activeConversation.turn_count > 0
                                ? "Untitled conversation"
                                : "Current conversation",
                          )}
                      </span>
                      <ChevronDown
                        className={`h-3 w-3 shrink-0 text-ink/45 transition-transform ${threadsOpen ? "rotate-180" : ""}`}
                      />
                    </button>
                    <button
                      type="button"
                      onClick={() => newConversation()}
                      disabled={threadBusy || boxState !== "online"}
                      className="inline-flex min-h-8 items-center gap-1 rounded-md border border-ink/10 px-2 text-[11px] text-ink/70 transition hover:bg-ink/10 disabled:opacity-50"
                      title={tm("New conversation")}
                    >
                      <Pencil className="h-3.5 w-3.5" />
                      <span className="hidden sm:inline">{tm("New conversation")}</span>
                    </button>
                    {threadsOpen && (
                      <>
                        <div
                          role="dialog"
                          aria-label={tm("Conversations")}
                          className="absolute left-0 top-full z-50 mt-2 max-h-80 w-80 overflow-y-auto rounded-xl border border-ink/10 bg-surface-3 py-1 shadow-2xl shadow-shade/60"
                        >
                          {conversations.map((c) => (
                            <div
                              key={c.id}
                              className={`group flex items-center gap-1 px-1 ${c.id === conversationId ? "bg-ink/[0.06]" : ""}`}
                            >
                              <button
                                type="button"
                                onClick={() => void openConversation(c.id)}
                                className="min-w-0 flex-1 px-2 py-2 text-left"
                              >
                                <div className="truncate text-[12px] text-ink">
                                  {c.title ||
                                    tm(
                                      c.id === "default"
                                        ? "Earlier ongoing conversation"
                                        : "Untitled conversation",
                                    )}
                                </div>
                                <div className="truncate text-[10.5px] text-ink/45">
                                  {c.id === "default" && c.title
                                    ? `${tm("Earlier ongoing conversation")} · `
                                    : ""}
                                  {c.turn_count} {tm("turns")}
                                  {c.case_ref ? ` · ${c.case_ref}` : ""}
                                  {c.drives?.length
                                    ? ` · ${c.drives.map((d) => d.split("/").pop()).join(", ")}`
                                    : ""}
                                </div>
                              </button>
                              <button
                                type="button"
                                onClick={() => {
                                  setThreadsOpen(false);
                                  setThreadDialog({ mode: "rename", id: c.id, title: c.title });
                                }}
                                className="rounded p-1 text-ink/45 opacity-0 transition hover:bg-ink/10 hover:text-ink group-hover:opacity-100"
                                title={tm("Rename conversation")}
                              >
                                <Pencil className="h-3.5 w-3.5" />
                              </button>
                              <button
                                type="button"
                                onClick={() => {
                                  setThreadsOpen(false);
                                  setThreadDialog({ mode: "delete", id: c.id, title: c.title });
                                }}
                                className="rounded p-1 text-ink/45 opacity-0 transition hover:bg-ink/10 hover:text-ink group-hover:opacity-100"
                                title={tm("Delete conversation")}
                              >
                                <X className="h-3.5 w-3.5" />
                              </button>
                            </div>
                          ))}
                          {conversations.length === 0 && (
                            <div className="px-3 py-2 text-[11px] text-ink/45">
                              {tm("No saved conversations yet.")}
                            </div>
                          )}
                          {hiddenConversations > 0 && (
                            <div className="px-3 py-2 text-[11px] leading-relaxed text-ink/45">
                              {tm(
                                "{n} earlier conversations used drives that are not available here, so they are not listed.",
                              ).replace("{n}", String(hiddenConversations))}
                            </div>
                          )}
                        </div>
                      </>
                    )}
                  </div>
                )}
                {chatPolicy.allow_switch && <div role="group" aria-label={tm("Chat profile")} className="flex shrink-0 items-center rounded-md border border-ink/10 p-0.5">
                  {(["grounded", "hybrid"] as const).map((profile) => (
                    <button
                      key={profile}
                      type="button"
                      aria-pressed={chatProfile === profile}
                      disabled={!chatPolicy.allow_switch || boxState !== "online" || liveBusy || !!wizard}
                      onClick={() => { voice.stopSpeaking(); setChosenProfile(profile); setPreviewFile(null); setPreviewCitation(null); }}
                      className={`inline-flex min-h-8 items-center gap-1 rounded px-2 text-[11px] disabled:cursor-default ${chatProfile === profile ? "bg-ink/15 text-ink" : "text-ink/55 hover:bg-ink/5"}`}
                      title={tm(profile === "grounded" ? "Grounded" : "Hybrid")}
                    >
                      {profile === "grounded" ? <Lock className="h-3 w-3" /> : <Sparkles className="h-3 w-3" />}
                      {tm(profile === "grounded" ? "Grounded" : "Hybrid")}
                    </button>
                  ))}
                </div>}
                {!analyst && (
                <button
                  onClick={() => setMobilePane("results")}
                  className="ml-auto inline-flex items-center gap-1.5 rounded-full border border-ink/10 bg-ink/[0.04] px-2.5 py-1 text-[11px] text-ink/70 transition hover:bg-ink/10 lg:hidden"
                >
                  <LayoutTemplate className="h-3.5 w-3.5" style={{ color: ACCENT_TEXT }} />
                  {tm(quickActions ? "Results" : "Tasks")}
                  {resultMessages.length + activeBackgroundJobs + unseenBackgroundJobs > 0 && (
                    <span
                      className="rounded-full px-1.5 text-[10px] font-semibold"
                      style={{ backgroundColor: `${ACCENT}22`, color: ACCENT_TEXT }}
                    >
                      {resultMessages.length + activeBackgroundJobs + unseenBackgroundJobs}
                    </span>
                  )}
                </button>
                )}
                {/* One agent on the box; with the office agent on, the composer's
                  work pack is the way to a task, so the picker steps aside. */}
                <div ref={agentMenuRef} className={`relative ml-auto ${officeOn ? "hidden" : ""}`}>
                  <button
                    onClick={() => setAgentMenuOpen((v) => !v)}
                    className="flex items-center gap-1.5 rounded-full border border-ink/10 bg-ink/[0.04] px-2.5 py-1 text-[11px] text-ink/70 transition hover:bg-ink/10"
                    aria-label={tm("AI agents")}
                  >
                    <Bot className="h-3.5 w-3.5" style={{ color: ACCENT_TEXT }} />
                    <span className="text-ink/80">
                      {tm(AGENTS.find((a) => a.id === activeAgent)?.name ?? "")}
                    </span>
                    <ChevronDown
                      className={`h-3 w-3 text-ink/45 transition-transform ${agentMenuOpen ? "rotate-180" : ""}`}
                    />
                  </button>
                  {agentMenuOpen && (
                    <>
                      <div
                        role="dialog"
                        aria-label={tm("AI agents")}
                        className="absolute right-0 z-50 mt-2 w-72 overflow-hidden rounded-xl border border-ink/10 bg-surface-3 shadow-2xl shadow-shade/60"
                      >
                        <div className="px-3 py-2 text-[11px] uppercase tracking-wider text-ink/40">
                          {t.activeAgents}
                        </div>
                        {AGENTS.map((a) => {
                          const Icon = a.icon;
                          const active = activeAgent === a.id;
                          return (
                            <button
                              key={a.id}
                              onClick={() => {
                                setActiveAgent(a.id);
                                setAgentMenuOpen(false);
                              }}
                              className={`flex w-full items-center gap-3 px-3 py-2.5 text-left transition hover:bg-ink/5 ${active ? "bg-ink/[0.06]" : ""}`}
                            >
                              <div className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-ink/5">
                                <Icon
                                  className="h-4 w-4"
                                  style={{ color: active ? ACCENT_TEXT : inkText(0.7) }}
                                />
                              </div>
                              <div className="min-w-0 flex-1">
                                <div className="truncate text-[13px] font-medium text-ink">
                                  {tm(a.name)}
                                </div>
                                <div className="truncate text-[11px] text-ink/50">{tm(a.desc)}</div>
                              </div>
                              {active && (
                                <span
                                  className="h-2 w-2 shrink-0 rounded-full"
                                  style={{ backgroundColor: ACCENT }}
                                />
                              )}
                            </button>
                          );
                        })}
                      </div>
                    </>
                  )}
                </div>
              </div>

              {/* Messages */}
              {/* Messages — slim styled scrollbar: with the composer pinned
                below, a hidden one left long answers looking complete. */}
              <div
                ref={scrollRef}
                className={`vvs-scroll overflow-y-auto px-3 py-6 sm:px-6 ${
                  freshChat ? "mt-auto min-h-0 flex-initial" : "flex-1"
                }`}
              >
                <div className="mx-auto flex max-w-3xl flex-col gap-5">
                  {chatMessages.map((m) => (
                    <div key={m.id} data-msg-id={m.id} className="scroll-mt-2">
                      <MessageView
                        msg={m}
                        inChat
                        onToggleAction={(aid) => toggleAction(m.id, aid)}
                        onCitation={openCitation}
                        onUpdateSlide={(sid, patch) => updateSlide(m.id, sid, patch)}
                        onEdit={(patch) => patchMessage(m.id, patch)}
                        onOpenFile={openFile}
                        onAsk={sendText}
                        onAnalyze={liveBusy ? undefined : analyzeCited}
                        onStop={(id) => void stopChatJob(id)}
                      />
                    </div>
                  ))}
                  {appMode === "analyst" && freshChat && (
                    <>
                      {watchlist && !purposeMissing && (
                        <WatchCard key={drive} drive={drive} onTemplate={putInComposer} />
                      )}
                      <ChatStarters
                        starters={starterInfo?.starters}
                        docQuestions={starterInfo?.docQuestions}
                        previous={conversations.find(
                          (c) => c.id !== conversationId && c.turn_count > 0,
                        )}
                        onOpen={(id) => void openConversation(id)}
                        onTemplate={putInComposer}
                      />
                    </>
                  )}
                  {/* Room for the last answer to reach the top — no more (see tailSpace) */}
                  {tailSpace > 0 && (
                    <div aria-hidden className="shrink-0" style={{ height: tailSpace }} />
                  )}
                </div>
              </div>

              {/* Composer */}
              <div
                className={`relative px-3 pt-2 pb-[max(0.75rem,env(safe-area-inset-bottom))] sm:px-6 ${
                  freshChat ? "mb-auto" : ""
                }`}
              >
                {/* Floating browse drive (matches screenshot) */}
                {!driveOpen && !analyst && (
                  <div className="pointer-events-none absolute -top-12 right-4 sm:right-8">
                    <button
                      onClick={() => setDriveOpen(true)}
                      className="pointer-events-auto inline-flex items-center gap-2 rounded-full border border-ink/10 bg-surface-3/90 px-3 py-1.5 text-xs text-ink/80 shadow-lg backdrop-blur hover:bg-ink/10 transition"
                    >
                      <Laptop className="h-3.5 w-3.5" /> {t.browseDriveFloating}
                    </button>
                  </div>
                )}

                {/* Quick actions live in the results column now (they produce
                  deliverables, not chat turns) — on mobile that column is a tab
                  away, so a shortcut back to it stays here. */}
                <div className={`mx-auto mb-2 max-w-3xl lg:hidden ${analyst ? "hidden" : "flex"}`}>
                  <button
                    onClick={() => setMobilePane("results")}
                    disabled={!!wizard}
                    className="inline-flex items-center gap-1.5 rounded-full border border-ink/10 bg-ink/[0.04] px-2.5 py-1.5 text-[11px] text-ink/75 transition hover:bg-ink/10 disabled:opacity-40"
                  >
                    <Zap className="h-3 w-3" style={{ color: ACCENT_TEXT }} />
                    {tm(quickActions ? "Quick actions" : "Tasks")}
                  </button>
                </div>

                {/* Guided dialog (spec F1/F3/F5 UX logic) */}
                {wizard?.pane === "chat" && wizardStep && (
                  <WizardPanel
                    kind={wizard.kind}
                    step={wizardStep}
                    stepIndex={wizard.stepIndex}
                    stepCount={wizardSteps.length}
                    files={files}
                    picked={wizard.files}
                    onPick={(ids) => setWizard((w) => (w ? { ...w, files: ids } : w))}
                    onAnswer={answerWizard}
                    onCancel={cancelWizard}
                  />
                )}

                {/* Slash menu — a command picker only. The task description
                  lives in the adapter (llm.py TASK_INSTRUCTIONS); canned
                  sub-prompts here would land in the retrieval query and
                  dilute it. */}
                {showSlash && !wizard && quickActions && (
                  <div className="mx-auto mb-2 max-w-3xl overflow-hidden rounded-xl border border-ink/10 bg-surface-3 shadow-xl max-h-[55vh] overflow-y-auto">
                    {SLASH_COMMANDS.filter((s) => s.cmd.startsWith(input.split(" ")[0] || "/")).map(
                      (s) => {
                        const Icon = s.icon;
                        return (
                          <button
                            key={s.cmd}
                            onClick={() => {
                              setInput(s.cmd + " ");
                              setShowSlash(false);
                              setTimeout(() => textareaRef.current?.focus(), 0);
                            }}
                            className="flex w-full items-center gap-3 px-3 py-2.5 text-left hover:bg-ink/5 transition"
                          >
                            <div className="grid h-7 w-7 place-items-center rounded-md bg-ink/5">
                              <Icon className="h-3.5 w-3.5" style={{ color: ACCENT_TEXT }} />
                            </div>
                            <div className="min-w-0">
                              <div className="text-sm font-medium" style={{ color: ACCENT_TEXT }}>
                                {tm(s.label)}
                              </div>
                              <div className="truncate text-xs text-ink/55">
                                {t.slashDesc[s.cmd] ?? s.desc}
                              </div>
                            </div>
                            <ChevronRight className="ml-auto h-4 w-4 text-ink/30" />
                          </button>
                        );
                      },
                    )}
                  </div>
                )}

                {/* The frame socket's channel to the ViVeSec page is gone
                  (frame-channel.ts): only a reload brings it back, so say so
                  rather than show the box as offline. */}
                {channelLost && (
                  <div className="mx-auto mb-2 flex max-w-3xl items-center gap-2 rounded-xl border border-rose-400/40 bg-rose-500/10 px-3 py-2 text-[12px] text-rose-800 dark:text-rose-100">
                    <AlertTriangle className="h-4 w-4 shrink-0" />
                    <span className="flex-1">
                      {tm(CHANNEL_LOST_TEXT)}
                      {input.trim() ? ` ${tm("Unsent text is kept.")}` : ""}
                    </span>
                    <button
                      onClick={() => reloadKeepingDraft(input)}
                      className="shrink-0 rounded-lg border border-rose-300/40 px-2 py-1 text-[11px] font-semibold transition hover:bg-rose-400/20"
                    >
                      <RefreshCw className="mr-1 inline h-3 w-3" />
                      {tm("Reload")}
                    </button>
                  </div>
                )}

                {/* No answer can be produced without the box: say so and block
                  the composer rather than degrade to something fabricated. */}
                {boxState !== "online" && !channelLost && (
                  <div className="mx-auto mb-2 flex max-w-3xl items-center gap-2 rounded-xl border border-rose-400/40 bg-rose-500/10 px-3 py-2 text-[12px] text-rose-800 dark:text-rose-100">
                    <AlertTriangle className="h-4 w-4 shrink-0" />
                    <span className="flex-1">
                      {boxState === "probing"
                        ? tm("Connecting to the AI Box…")
                        : tm("AI Box unreachable — no answer can be produced.")}
                      {boxDetail ? ` (${boxDetail})` : ""}
                    </span>
                    <button
                      onClick={() => void probeBox()}
                      disabled={boxState === "probing"}
                      className="shrink-0 rounded-lg border border-rose-300/40 px-2 py-1 text-[11px] font-semibold transition hover:bg-rose-400/20 disabled:opacity-50"
                    >
                      <RefreshCw className="mr-1 inline h-3 w-3" />
                      {tm("Retry")}
                    </button>
                  </div>
                )}

                {noDrive && boxState === "online" && (
                  <div className="mx-auto mb-2 flex max-w-3xl items-center gap-2 rounded-xl border border-amber-300/40 bg-amber-400/10 px-3 py-2 text-[12px] text-amber-800 dark:text-amber-50">
                    <AlertTriangle className="h-4 w-4 shrink-0" />
                    <span className="flex-1">
                      {tm(NO_DRIVE_TEXT)}
                    </span>
                  </div>
                )}

                {purposeMissing && boxState === "online" && (
                  <div className="mx-auto mb-2 flex max-w-3xl items-center gap-2 rounded-xl border border-amber-300/40 bg-amber-400/10 px-3 py-2 text-[12px] text-amber-800 dark:text-amber-50">
                    <Scale className="h-4 w-4 shrink-0" />
                    <span className="flex-1">{tm(purposeText(purposeConfig, "banner"))}</span>
                    <button
                      onClick={() => setPurposeDialog(true)}
                      className="shrink-0 rounded-lg border border-amber-300/40 px-2 py-1 text-[11px] font-semibold transition hover:bg-amber-400/20"
                    >
                      {tm(purposeAction(purposeConfig))}
                    </button>
                  </div>
                )}

                {recordsHidden && boxState === "online" && (
                  <div className="mx-auto mb-2 flex max-w-3xl items-center gap-2 rounded-xl border border-amber-300/40 bg-amber-400/10 px-3 py-2 text-[12px] text-amber-800 dark:text-amber-50">
                    <Users className="h-4 w-4 shrink-0" />
                    <span className="flex-1">{tm(RECORDS_HIDDEN_TEXT)}</span>
                  </div>
                )}

                {noRoom && boxState === "online" && (
                  <div className="mx-auto mb-2 flex max-w-3xl items-center gap-2 rounded-xl border border-amber-300/40 bg-amber-400/10 px-3 py-2 text-[12px] text-amber-800 dark:text-amber-50">
                    <Lock className="h-4 w-4 shrink-0" />
                    <span className="flex-1">{tm(NO_ROOM_TEXT)}</span>
                  </div>
                )}

                {officeOn && workPackOpen && (
                  <div className="mx-auto max-w-3xl">
                    {packLimit && (
                      <PackLimitPanel
                        key={packLimit.query}
                        coverage={packLimit.coverage}
                        drive={drive}
                        busy={liveBusy}
                        onRun={(choice) => void runOfficeTask(packLimit.query, choice)}
                        onClose={() => setPackLimit(null)}
                      />
                    )}
                    <WorkPackComposer
                      drive={drive}
                      pack={workPack}
                      params={taskParams}
                      onPack={changeWorkPack}
                      onParams={setTaskParams}
                      onClose={clearWorkPack}
                      fromChat={packFromChat}
                      onBackToChat={() => chooseOfficeMode("chat")}
                      sample={taskSample}
                      onSample={setTaskSample}
                      withReport={taskWithReport}
                      onWithReport={setTaskWithReport}
                    />
                  </div>
                )}

                {uiUpdateAvailable && (
                  <div className="mx-auto mb-2 flex max-w-3xl items-center gap-2 rounded-xl border border-brand-soft/40 bg-brand/10 px-3 py-2 text-[12px] text-brand-pale">
                    <Sparkles className="h-4 w-4 shrink-0" />
                    <span className="flex-1">
                      {tm("A new version of the interface is available.")}
                      {input.trim() ? ` ${tm("Unsent text is kept.")}` : ""}
                    </span>
                    <button
                      onClick={() => reloadKeepingDraft(input)}
                      disabled={liveBusy}
                      className="shrink-0 rounded-lg border border-brand-soft/40 px-2 py-1 text-[11px] font-semibold transition hover:bg-brand/20 disabled:opacity-50"
                    >
                      <RefreshCw className="mr-1 inline h-3 w-3" />
                      {tm("Reload")}
                    </button>
                  </div>
                )}

                <div className="mx-auto flex max-w-3xl items-end gap-2 rounded-2xl border border-ink/10 bg-surface-3 px-2 py-1.5 focus-within:border-ink/20 transition">
                  {/* R-M3: chat or task, the user's choice. */}
                  {officeOn && (
                    <div
                      role="radiogroup"
                      aria-label={`${tm("Chat")} / ${tm("Task")}`}
                      className="mb-1 flex shrink-0 rounded-lg border border-ink/10 p-0.5 text-[11px]"
                    >
                      {(["chat", "task"] as const).map((mode) => (
                        <button
                          key={mode}
                          type="button"
                          role="radio"
                          aria-checked={officeMode === mode}
                          onClick={() => chooseOfficeMode(mode)}
                          disabled={liveBusy || !!wizard}
                          title={tm(
                            mode === "chat"
                              ? "Chat: the box answers, and offers to run a request as a task when it looks like one."
                              : "Task: the request runs as a task on whole files. The box proposes the files, or you choose them.",
                          )}
                          className="flex h-7 items-center gap-1 rounded-md px-2 font-medium transition disabled:opacity-40"
                          style={
                            officeMode === mode
                              ? { backgroundColor: ACCENT, color: ON_ACCENT }
                              : { color: inkText(0.6) }
                          }
                        >
                          {mode === "chat" ? (
                            <MessageSquare className="h-3.5 w-3.5" />
                          ) : (
                            <Briefcase className="h-3.5 w-3.5" />
                          )}
                          <span className="hidden sm:inline">
                            {tm(mode === "chat" ? "Chat" : "Task")}
                          </span>
                        </button>
                      ))}
                    </div>
                  )}
                  <textarea
                    ref={textareaRef}
                    rows={1}
                    value={input}
                    disabled={boxState !== "online" || liveBusy || !!wizard}
                    onChange={(e) => {
                      setInput(e.target.value);
                      // The menu picks a command; once one is chosen it gets out of the way.
                      setShowSlash(e.target.value.startsWith("/") && !e.target.value.includes(" "));
                    }}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && !e.shiftKey) {
                        e.preventDefault();
                        handleSend();
                      }
                    }}
                    placeholder={
                      boxState !== "online"
                        ? noAnswerText
                        : voice.micState === "recording"
                          ? tm("Listening… press the square to send.")
                          : voice.micState === "transcribing"
                            ? tm("Transcribing on the AI Box…")
                            : wizard
                              ? tm("Answer the question above to continue.")
                              : liveBusy
                                ? tm("The local model is thinking…")
                                : officeOn && officeMode === "task"
                                  ? packSize(workPack) > 0
                                    ? tm("Write what the task should do with the chosen files…")
                                    : tm(
                                        "Describe the task. The box proposes the files, or choose them yourself.",
                                      )
                                  : t.inputPlaceholder
                    }
                    className="max-h-40 flex-1 resize-none bg-transparent py-2 text-sm text-ink placeholder:text-ink/40 outline-none disabled:cursor-not-allowed"
                  />
                  {/* E30: a task on chosen folders and files (the work pack). */}
                  {officeOn && (
                    <button
                      onClick={() => setWorkPackOpen((v) => !v)}
                      className="relative grid h-9 w-9 place-items-center rounded-lg transition hover:bg-ink/10 disabled:opacity-40"
                      style={{ color: workPackOpen ? ACCENT_TEXT : inkText(0.6) }}
                      disabled={boxState !== "online" || liveBusy || !!wizard || noRoom || noDrive}
                      title={tm("Choose folders and files")}
                      aria-pressed={workPackOpen}
                    >
                      <FolderOpen className="h-4 w-4" />
                      {packSize(workPack) > 0 && (
                        <span
                          className="absolute -right-0.5 -top-0.5 rounded-full px-1 text-[9px] font-semibold"
                          style={{ backgroundColor: ACCENT, color: ON_ACCENT }}
                        >
                          {packSize(workPack)}
                        </span>
                      )}
                    </button>
                  )}
                  {/* Voice mode: dictate a question, and read the last answer
                      back. Both engines run on the box. */}
                  {(voice.micSupported || voiceCaps.stt) && (
                    <button
                      onClick={() =>
                        voice.micState === "recording"
                          ? voice.stopRecording()
                          : void voice.startRecording()
                      }
                      className="grid h-9 w-9 place-items-center rounded-lg transition hover:bg-ink/10 disabled:opacity-40"
                      style={{
                        color: voice.micState === "recording" ? DANGER_TEXT : inkText(0.6),
                      }}
                      disabled={
                        !voice.micSupported ||
                        voice.micState === "transcribing" ||
                        boxState !== "online" ||
                        liveBusy
                      }
                      title={
                        voice.micBlockedReason
                          ? tm(voice.micBlockedReason)
                          : voice.micState === "recording"
                            ? tm("Stop recording and send")
                            : tm("Ask by voice")
                      }
                    >
                      {voice.micState === "transcribing" ? (
                        <Loader2 className="h-4 w-4 animate-spin" />
                      ) : voice.micState === "recording" ? (
                        <Square className="h-3.5 w-3.5 fill-current" />
                      ) : (
                        <Mic className="h-4 w-4" />
                      )}
                    </button>
                  )}
                  {lastSpeakable && (
                    <button
                      onClick={() =>
                        voice.speaking ? voice.stopSpeaking() : void voice.speak(lastSpeakable)
                      }
                      className="grid h-9 w-9 place-items-center rounded-lg text-ink/60 transition hover:bg-ink/10"
                      title={voice.speaking ? tm("Stop reading") : tm("Read the last answer")}
                      aria-label={voice.speaking ? tm("Stop reading") : tm("Read the last answer")}
                      aria-pressed={voice.speaking}
                    >
                      {voice.speaking ? (
                        <VolumeX className="h-4 w-4" />
                      ) : (
                        <Volume2 className="h-4 w-4" />
                      )}
                    </button>
                  )}
                  <button
                    onClick={handleSend}
                    className="grid h-9 w-9 place-items-center rounded-lg transition disabled:opacity-40"
                    style={{
                      backgroundColor: input.trim() ? ACCENT : "transparent",
                      color: input.trim() ? ON_ACCENT : inkText(0.6),
                    }}
                    disabled={!input.trim() || boxState !== "online" || liveBusy || !!wizard}
                    title={tm("Send")}
                    aria-label={tm("Send")}
                  >
                    <Send className="h-4 w-4" />
                  </button>
                </div>
                <div className="mx-auto mt-1.5 flex max-w-3xl items-center justify-center gap-1.5 text-[10px] text-ink/35">
                  <Lock className="h-3 w-3" /> {t.encryptedFooter}
                  {/* Release identity (E01): hover shows the UI and AI Box versions. */}
                  {(() => {
                    const differs = boxVersion !== undefined && versionDiffers(UI_BUILD, boxVersion);
                    const details = [
                      `${tm("UI version")}: ${UI_BUILD.label}`,
                      `${tm("AI Box version")}: ${
                        boxVersion === undefined ? "…" : (boxVersion?.release ?? tm("not reported"))
                      }`,
                      ...(boxVersion && !boxVersion.consistent
                        ? [tm("AI Box components run different builds")]
                        : []),
                      ...(differs && boxVersion?.consistent
                        ? [tm("The UI and the AI Box run different versions")]
                        : []),
                    ].join("\n");
                    return (
                      <span
                        className="inline-flex min-w-0 items-center gap-1 truncate"
                        title={details}
                        aria-label={details}
                      >
                        · v{UI_BUILD.label}
                        {differs && <AlertTriangle className="h-3 w-3 shrink-0 text-amber-700/80 dark:text-amber-300/80" />}
                      </span>
                    );
                  })()}
                </div>
              </div>
            </main>

            {/* Results column — quick actions and the cards they produce */}
            <section
              className={`h-full min-w-0 flex-1 basis-0 flex-col border-ink/5 transition-all duration-500 lg:order-2 lg:border-l ${
                analyst || graphOpen
                  ? "hidden"
                  : `lg:flex ${mobilePane === "results" ? "flex" : "hidden"}`
              }`}
            >
              <div className="flex items-center gap-2 border-b border-ink/5 px-4 py-2.5">
                {selectedJobId ? (
                  <>
                    <button
                      onClick={() => setSelectedJobId(null)}
                      className="grid h-7 w-7 shrink-0 place-items-center rounded-md hover:bg-ink/10"
                      aria-label={tm("Back to tasks")}
                      title={tm("Back to tasks")}
                    >
                      <ArrowLeft className="h-4 w-4 text-ink/60" />
                    </button>
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-sm font-medium">
                        {selectedJob?.query || tm("Background result")}
                      </div>
                      <div className="text-[10.5px] text-ink/40">
                        {selectedJob?.kind === "office_task"
                          ? [
                              tm("Task on files"),
                              selectedJob.status === "done"
                                ? officeOutcomeText(selectedJob.task_status, tm)
                                : null,
                            ]
                              .filter(Boolean)
                              .join(" · ")
                          : tm("Completed")}
                      </div>
                    </div>
                    <button
                      onClick={() => setSelectedJobId(null)}
                      className="grid h-7 w-7 shrink-0 place-items-center rounded-md hover:bg-ink/10"
                      aria-label={tm("Close")}
                    >
                      <X className="h-4 w-4 text-ink/50" />
                    </button>
                  </>
                ) : (
                  <>
                    <button
                      onClick={() => setMobilePane("chat")}
                      className="grid h-7 w-7 place-items-center rounded-md hover:bg-ink/10 lg:hidden"
                      aria-label={tm("Conversation")}
                    >
                      <ArrowLeft className="h-4 w-4 text-ink/60" />
                    </button>
                    <Zap className="h-4 w-4" style={{ color: ACCENT_TEXT }} />
                    <div className="text-sm font-medium">
                      {tm(quickActions ? "Quick actions" : "Tasks")}
                    </div>
                    {unseenBackgroundJobs > 0 || activeBackgroundJobs > 0 ? (
                      <button
                        onClick={() => {
                          setJobFilter(unseenBackgroundJobs > 0 ? "new" : "active");
                          resultScrollRef.current?.scrollTo({ top: 0, behavior: "smooth" });
                        }}
                        className="ml-auto rounded-full border border-ink/10 bg-ink/[0.06] px-2 py-0.5 text-[11px] text-ink/70 transition hover:bg-ink/10"
                      >
                        {unseenBackgroundJobs > 0
                          ? `${unseenBackgroundJobs} ${tm("new")}`
                          : `${activeBackgroundJobs} ${tm("active")}`}
                      </button>
                    ) : (
                      <div className="ml-auto text-[11px] text-ink/40">
                        {resultMessages.length > 0 ? resultMessages.length : ""}
                      </div>
                    )}
                  </>
                )}
              </div>

              {/* Action launcher — the agent decides which quick actions exist.
                Hidden while a result is open so reading gets the whole column;
                the back arrow in the header brings it right back. */}
              {!selectedJobId && quickActions && (
              <div className="shrink-0 border-b border-ink/5 p-3">
                <div className="grid grid-cols-2 gap-1.5 xl:grid-cols-3">
                  {(() => {
                    const agent = AGENTS.find((a) => a.id === activeAgent);
                    const allowed = new Set<SlashCmd>(agent?.commands ?? []);
                    return SLASH_COMMANDS.filter((s) => allowed.has(s.cmd));
                  })().map((s) => {
                    const Icon = s.icon;
                    const active = pendingAction === s.cmd;
                    return (
                      <button
                        key={s.cmd}
                        disabled={!!wizard || boxState !== "online" || liveBusy}
                        onClick={() => launchAction(s.cmd)}
                        title={t.slashDesc[s.cmd] ?? s.desc}
                        className={`flex items-center gap-2 rounded-lg border px-2.5 py-2 text-left transition hover:bg-ink/10 disabled:opacity-40 ${
                          active
                            ? "border-ink/30 bg-ink/[0.08]"
                            : "border-ink/10 bg-ink/[0.04] hover:border-ink/25"
                        }`}
                      >
                        <Icon className="h-3.5 w-3.5 shrink-0" style={{ color: ACCENT_TEXT }} />
                        <span className="min-w-0 flex-1">
                          <span className="block truncate text-[12px] text-ink/85">{s.cmd}</span>
                          <span className="block truncate text-[10.5px] text-ink/40">
                            {t.slashDesc[s.cmd] ?? s.desc}
                          </span>
                        </span>
                      </button>
                    );
                  })}
                </div>

                {pendingAction && (
                  <div className="mt-2 flex gap-2">
                    <input
                      autoFocus
                      value={actionBrief}
                      onChange={(e) => setActionBrief(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") submitAction();
                        if (e.key === "Escape") setPendingAction(null);
                      }}
                      placeholder={
                        pendingAction === "/search"
                          ? tm("What are you looking for?")
                          : tm("What should it cover? (optional)")
                      }
                      className="min-w-0 flex-1 rounded-lg border border-ink/10 bg-shade/25 px-3 py-2 text-[12.5px] text-ink placeholder:text-ink/35 outline-none focus:border-ink/25"
                    />
                    <button
                      onClick={submitAction}
                      disabled={pendingAction === "/search" && !actionBrief.trim()}
                      className="rounded-lg px-3 py-2 text-[12px] font-semibold disabled:opacity-40"
                      style={{ backgroundColor: ACCENT, color: ON_ACCENT }}
                    >
                      {tm("Run")}
                    </button>
                    <button
                      onClick={() => setPendingAction(null)}
                      className="grid h-9 w-9 shrink-0 place-items-center rounded-lg hover:bg-ink/10"
                      aria-label={tm("Cancel")}
                    >
                      <X className="h-4 w-4 text-ink/50" />
                    </button>
                  </div>
                )}

                {wizard?.pane === "results" && wizardStep && (
                  <WizardPanel
                    kind={wizard.kind}
                    step={wizardStep}
                    stepIndex={wizard.stepIndex}
                    stepCount={wizardSteps.length}
                    files={files}
                    picked={wizard.files}
                    onPick={(ids) => setWizard((w) => (w ? { ...w, files: ids } : w))}
                    onAnswer={answerWizard}
                    onCancel={cancelWizard}
                  />
                )}
              </div>
              )}

              <div
                ref={resultScrollRef}
                className="vvs-scroll min-h-0 flex-1 overflow-y-auto px-3 py-4 sm:px-4"
              >
                {selectedJobId ? (
                  <div className="mx-auto max-w-2xl">
                    {selectedJob?.kind === "office_task" ? (
                      <OfficeTaskPanel jobId={selectedJobId} />
                    ) : selectedJobMessage ? (
                      <div data-result-id={selectedJobMessage.id} className="scroll-mt-2">
                        <MessageView
                          msg={selectedJobMessage}
                          onToggleAction={(aid) => toggleAction(selectedJobMessage.id, aid)}
                          onCitation={openCitation}
                          onUpdateSlide={(sid, patch) =>
                            updateSlide(selectedJobMessage.id, sid, patch)
                          }
                          onEdit={(patch) => patchMessage(selectedJobMessage.id, patch)}
                          onOpenFile={openFile}
                        />
                      </div>
                    ) : selectedJob?.schedule_id && selectedJob.status !== "done" ? (
                      <div className="mt-10 text-center text-[12px] text-ink/60">
                        {scheduleOutcomeText(selectedJob.schedule, tm) ??
                          tm("The scheduled task did not complete.")}
                        {selectedJob.error ? ` (${selectedJob.error})` : ""}
                      </div>
                    ) : (
                      <div className="mt-10 flex flex-col items-center gap-2 text-[12px] text-ink/40">
                        <Loader2 className="h-4 w-4 animate-spin" />
                        {tm("Loading the result…")}
                      </div>
                    )}
                    {!officeOn && selectedJob && drive && (
                      <div className="mt-4">
                        <MatrixScheduleButton job={selectedJob} drive={drive} />
                      </div>
                    )}
                    <button
                      onClick={() => setSelectedJobId(null)}
                      className="mt-6 flex w-full items-center justify-center gap-2 rounded-lg border border-ink/10 bg-ink/[0.04] px-3 py-2 text-[12px] text-ink/70 transition hover:bg-ink/10"
                    >
                      <ArrowLeft className="h-3.5 w-3.5" /> {tm("Back to tasks")}
                    </button>
                  </div>
                ) : (
                <div className="mx-auto flex max-w-2xl flex-col gap-5">
                  {drive && (
                    <ScheduleList
                      drive={drive}
                      refreshKey={scheduleRefreshKey}
                      onOpenTask={openJob}
                    />
                  )}
                  {showJobsPanel && (
                    <div className="border-b border-ink/10 pb-3">
                      <div className="mb-2 flex items-center gap-2 text-[11px] font-semibold uppercase text-ink/45">
                        <Loader2
                          className={`h-3.5 w-3.5 ${activeBackgroundJobs ? "animate-spin" : ""}`}
                        />
                        {tm("Background jobs")}
                        <span className="ml-auto font-normal normal-case text-ink/30">
                          {jobGroups.total}
                        </span>
                      </div>
                      {casesOffered && (caseOptions.length > 0 || caseFilter) && (
                        <select
                          value={caseFilter}
                          onChange={(e) => setCaseFilter(e.target.value)}
                          aria-label={tm("Filter by case number")}
                          className="mb-2 w-full rounded-lg border border-ink/10 bg-shade/25 px-2 py-1.5 text-[12px] text-ink outline-none focus:border-ink/30"
                        >
                          <option value="">{tm("All case numbers")}</option>
                          {caseFilter && !caseOptions.some((c) => c.case_ref === caseFilter) && (
                            <option value={caseFilter}>{caseFilter}</option>
                          )}
                          {caseOptions.map((item) => (
                            <option key={item.case_ref} value={item.case_ref}>
                              {item.case_ref}
                            </option>
                          ))}
                        </select>
                      )}
                        {systemNoticeOffer && (
                          <button
                            onClick={() =>
                              void askSystemNotice().then(() =>
                                setSystemNoticeOffer(canAskSystemNotice()),
                              )
                            }
                            className="mb-2 text-[10.5px] text-ink/50 underline-offset-2 hover:text-ink hover:underline"
                          >
                            {tm("Notify me when a task finishes")}
                          </button>
                        )}
                        {jobsError && (
                          <div className="mb-2 text-[11px] text-rose-700 dark:text-rose-300">
                            {NO_ROOM_ERROR.test(jobsError) ? tm(NO_ROOM_TEXT) : jobsError}
                          </div>
                        )}
                      {jobsSupported === false && (
                        <div className="mb-2 text-[11px] leading-relaxed text-amber-800/80 dark:text-amber-200/80">
                          {tm(
                            "Background recovery will be available after the AI Box adapter is updated.",
                          )}
                        </div>
                      )}
                      {/* Filters and search only earn their space once the list
                        is long enough to need them. */}
                      {(listedBackgroundJobs > 3 || jobFilter !== "all") && (
                        <div className="mb-2 flex flex-wrap items-center gap-1.5">
                          {(
                            [
                              ["all", "All", listedBackgroundJobs],
                              ["active", "Active", activeBackgroundJobs],
                              ["new", "New", unseenBackgroundJobs],
                            ] as const
                          ).map(([key, label, count]) => (
                            <button
                              key={key}
                              onClick={() => setJobFilter(key)}
                              disabled={key !== "all" && count === 0 && jobFilter !== key}
                              className={`rounded-full border px-2 py-0.5 text-[10.5px] transition disabled:opacity-30 ${
                                jobFilter === key
                                  ? "border-ink/30 bg-ink/[0.1] text-ink/85"
                                  : "border-ink/10 bg-ink/[0.03] text-ink/55 hover:bg-ink/10"
                              }`}
                            >
                              {tm(label)} {count > 0 ? count : ""}
                            </button>
                          ))}
                        </div>
                      )}
                      {listedBackgroundJobs > 8 && (
                        <div className="mb-2 flex items-center gap-2 rounded-lg border border-ink/10 bg-shade/25 px-2 py-1.5">
                          <Search className="h-3.5 w-3.5 shrink-0 text-ink/35" />
                          <input
                            value={jobSearch}
                            onChange={(e) => setJobSearch(e.target.value)}
                            placeholder={tm("Filter tasks")}
                            className="min-w-0 flex-1 bg-transparent text-[12px] text-ink placeholder:text-ink/35 outline-none"
                          />
                          {jobSearch && (
                            <button
                              onClick={() => setJobSearch("")}
                              className="shrink-0 text-ink/40 hover:text-ink"
                              aria-label={tm("Cancel")}
                            >
                              <X className="h-3.5 w-3.5" />
                            </button>
                          )}
                        </div>
                      )}
                      {jobGroups.total === 0 ? (
                        <div className="py-3 text-center text-[11.5px] text-ink/35">
                          {tm("No task matches the filter.")}
                        </div>
                      ) : (
                        <div className="border-y border-ink/5">
                          {jobGroups.active.length > 0 && (
                            <div className="divide-y divide-ink/5">
                              {jobGroupHeadings && jobGroupHeading(tm("In progress"), jobGroups.active.length)}
                              {jobGroups.active.map(renderJobRow)}
                            </div>
                          )}
                          {jobGroups.today.length > 0 && (
                            <div className="divide-y divide-ink/5">
                              {jobGroupHeadings && jobGroupHeading(tm("Today"), jobGroups.today.length)}
                              {jobGroups.today.map(renderJobRow)}
                            </div>
                          )}
                          {jobGroups.earlier.length > 0 && (
                            <div className="divide-y divide-ink/5">
                              <button
                                onClick={() => setEarlierJobsOpen((v) => !v)}
                                className="flex w-full items-center gap-1.5 px-1 py-2 text-[10px] font-semibold uppercase tracking-wide text-ink/30 transition hover:text-ink/60"
                              >
                                {earlierJobsVisible ? (
                                  <ChevronDown className="h-3 w-3" />
                                ) : (
                                  <ChevronRight className="h-3 w-3" />
                                )}
                                {tm("Earlier")} · {jobGroups.earlier.length}
                              </button>
                              {earlierJobsVisible &&
                                jobGroups.earlier.slice(0, earlierJobsShown).map(renderJobRow)}
                              {earlierJobsVisible && jobGroups.earlier.length > earlierJobsShown && (
                                <button
                                  onClick={() => setEarlierJobsShown((n) => n + 30)}
                                  className="w-full px-1 py-2 text-[11px] text-ink/50 transition hover:text-ink/80"
                                >
                                  {tm("Show more")} ({jobGroups.earlier.length - earlierJobsShown})
                                </button>
                              )}
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  )}
                    {tasksElsewhere.length > 0 && (
                      <div className="text-[11px] leading-relaxed text-ink/50">
                        {tm(
                          "{n} more tasks were started on another drive ({drives}). They are listed when that drive is the active one.",
                        )
                          .replace(
                            "{n}",
                            String(tasksElsewhere.reduce((sum, item) => sum + item.count, 0)),
                          )
                          .replace(
                            "{drives}",
                            tasksElsewhere.map((item) => driveNameOf(item.drive)).join(", "),
                          )}
                      </div>
                    )}
                  {inlineResultMessages.length === 0 && backgroundJobs.length === 0 ? (
                    <div className="mx-auto mt-10 max-w-xs text-center text-[12px] leading-relaxed text-ink/40">
                      {tm(
                        quickActions
                          ? "Pick a quick action above — the generated documents, decks and search results appear here."
                          : "The tasks you start from the chat and their results appear here.",
                      )}
                    </div>
                  ) : (
                    inlineResultMessages.map((m) => (
                      <div key={m.id} data-result-id={m.id} className="scroll-mt-2">
                        <MessageView
                          msg={m}
                          onToggleAction={(aid) => toggleAction(m.id, aid)}
                          onCitation={openCitation}
                          onUpdateSlide={(sid, patch) => updateSlide(m.id, sid, patch)}
                          onEdit={(patch) => patchMessage(m.id, patch)}
                          onOpenFile={openFile}
                          onStop={(id) => void stopChatJob(id)}
                        />
                      </div>
                    ))
                  )}
                </div>
                )}
              </div>
            </section>

            {/* PDF preview pane — takes the drive's place on the right */}
            {previewFile && driveOpen && (
              <PdfPreviewPane
                file={previewFile}
                citation={previewCitation}
                evidence={viewerCitations}
                drive={drive}
                // Beside the relationships the document never takes the chat's place.
                mode={graphOpen ? "side" : viewerMode}
                matchCount={viewerCitations.length}
                matchIndex={viewerIndex}
                onPrevMatch={() => goMatch(-1)}
                onNextMatch={() => goMatch(1)}
                onToggleMode={() => setViewerMode((m) => (m === "split" ? "side" : "split"))}
                onClose={() => {
                  setPreviewFile(null);
                  setPreviewCitation(null);
                }}
                onClearCitation={() => setPreviewCitation(null)}
              >
                {!analyst && (
                <div className="border-t border-ink/5 p-3">
                  <button
                    className="flex w-full items-center justify-center gap-2 rounded-lg px-3 py-2 text-xs font-medium disabled:opacity-40"
                    style={{ backgroundColor: ACCENT, color: ON_ACCENT }}
                    disabled={boxState !== "online" || liveBusy || !!wizard}
                    onClick={() => analyzeDocument(previewFile)}
                  >
                    <Zap className="h-3.5 w-3.5" /> {tm("Analyze with AI")}
                  </button>
                </div>
                )}
              </PdfPreviewPane>
            )}

            {/* Drive — hidden while a document is open above it, and beside the relationships */}
            {!previewFile && !analyst && !graphOpen && (
              <DrivePanel
                open={driveOpen}
                onClose={() => {
                  setDriveOpen(false);
                  setPreviewFile(null);
                  setPreviewCitation(null);
                }}
                files={filteredFiles}
                search={driveSearch}
                setSearch={setDriveSearch}
                view={driveView}
                setView={setDriveView}
                highlightedId={highlightedFileId}
                onPickerOpen={() => setPickerOpen((v) => !v)}
                pickerOpen={pickerOpen}
                onOpenExplorer={() => setExplorerOpen(true)}
                onSelectFile={(f) => {
                  setPickerOpen(false);
                  setPreviewFile(f);
                  setPreviewCitation(null);
                  setViewerMode("side");
                }}
                onSnippetSelect={(c) => openCitation(c)}
                drives={drives}
                drive={drive}
                driveName={driveName}
                drivePicker={drivePicker}
                onSelectDrive={selectDrive}
                folders={folders}
                cwd={cwd}
                browseRoot={cwdRoot}
                browseName={driveNameOf(cwdRoot)}
                browseMulti={browseMulti}
                browseLabel={selectedDrives.length ? tm("Selected drives") : tm("All drives")}
                onOpenFolder={(p) => {
                  setDriveSearch("");
                  openBrowseFolder(p);
                }}
                searching={searchHits !== null}
                searchTruncated={searchTruncated}
                loading={filesLoading}
                error={filesError}
                onRefresh={() => openBrowseFolder(cwd)}
                scopeDrives={scopeDrives}
                selectedDrives={selectedDrives}
                onToggleScopeDrive={toggleScopeDrive}
                onClearScope={() => changeScopeSelection({ mode: "all", drives: [] })}
                scopeProbed={scopeProbed}
                excludeMarkers={excludeMarkers}
                onInsertFile={(f) => {
                  setPickerOpen(false);
                  setMessages((m) => [
                    ...m,
                    {
                      id: uid(),
                      role: "ai",
                      name: "ViVeSec AI",
                      ts: nowTs(),
                      kind: "file",
                      fileId: f.id,
                    },
                  ]);
                }}
                onAnalyze={(f) => {
                  setPickerOpen(false);
                  analyzeDocument(f);
                }}
                getFile={(id) => files.find((f) => f.id === id)}
              />
            )}
            {graphMounted && (
              <GraphPanel
                // A new investigation or another drive starts it afresh: what was
                // found on one drive is never shown next to another.
                key={`${graphKey}:${drive}`}
                drive={drive}
                initial={graphInitial}
                visible={graphOpen}
                title={graphLabel}
                watchlist={watchlist}
                purposeNote={purposeMissing ? tm(purposeText(purposeConfig, "banner")) : null}
                purposeAction={tm(purposeAction(purposeConfig))}
                recordsNote={recordsHidden ? tm(RECORDS_HIDDEN_TEXT) : null}
                onAskPurpose={() => setPurposeDialog(true)}
                onClose={() => setGraphOpen(false)}
                onOpenSource={(s: GraphSource) => {
                  // The document opens beside the picture; the view stays.
                  openCitation({
                    fileId: s.path,
                    page: s.page,
                    label: s.path.split("/").pop() ?? s.path,
                    snippet: s.quote,
                  });
                  setViewerMode("side");
                }}
              />
            )}
          </div>
        </div>
      </div>
      {explorerOpen && (
        <DriveExplorerModal
          files={filteredFiles}
          folders={folders}
          drive={cwdRoot}
          driveName={driveNameOf(cwdRoot)}
          locations={browseMulti ? browseLocations : undefined}
          locationsLabel={selectedDrives.length ? tm("Selected drives") : tm("All drives")}
          cwd={cwd}
          search={driveSearch}
          searching={searchHits !== null}
          searchTruncated={searchTruncated}
          loading={filesLoading}
          error={filesError}
          onSearch={setDriveSearch}
          onNavigate={openBrowseFolder}
          onRefresh={() => openBrowseFolder(cwd)}
          onOpen={(file) => {
            setExplorerOpen(false);
            setDriveOpen(true);
            setPreviewFile(file);
            setPreviewCitation(null);
            setViewerMode("side");
          }}
          onClose={() => setExplorerOpen(false)}
        />
      )}
      {storeOpen && drive && (
        <DocumentStoreModal
          drive={drive}
          purposeDialogOpen={purposeDialog}
          onPurposeRequired={(code) => {
            if (code === "case_numbering_off") {
              setPurposeValue((current) => ({ legalBasis: current.legalBasis }));
            }
            setPurposeDialog(true);
          }}
          onOpen={(path) => {
            setStoreOpen(false);
            if (!analyst) openBrowseFolder(cwd);
            openFile(path);
            setViewerCitations([]);
            setViewerIndex(0);
            setViewerMode("split");
          }}
          onClose={() => {
            setStoreOpen(false);
            // Uploads and deletes may have changed the folder on screen.
            if (!analyst) openBrowseFolder(cwd);
          }}
        />
      )}
      {purposeDialog &&
        (purposeConfig.caseNumbering && purposeConfig.fields.includes("case_ref") ? (
          <CaseDialog
            config={purposeConfig}
            value={purposeValue}
            onCancel={() => setPurposeDialog(false)}
            onSave={(value) => {
              setPurposeValue(value);
              setPurposeDialog(false);
            }}
          />
        ) : (
          <PurposeDialog
            config={purposeConfig}
            value={purposeValue}
            onCancel={() => setPurposeDialog(false)}
            onSave={(value) => {
              setPurposeValue(value);
              setPurposeDialog(false);
            }}
          />
        ))}
      {threadDialog && (
        <ThreadDialog
          mode={threadDialog.mode}
          title={threadDialog.title}
          onCancel={() => setThreadDialog(null)}
          onConfirm={(value) =>
            void (threadDialog.mode === "rename"
              ? renameThread(threadDialog.id, value)
              : deleteThread(threadDialog.id))
          }
        />
      )}
    </AppContexts>
  );
}

/* ---------- Subcomponents ---------- */

/** The English source sentence (i18n-data.ts) that asks for the purpose the box
 *  wants: before asking (banner) or in the dialog. */
function purposeText(config: AdapterPurposeConfig, place: "banner" | "dialog"): string {
  const caseRef = config.fields.includes("case_ref");
  const basis = config.fields.includes("legal_basis");
  const which =
    caseRef && basis ? (config.require === "all" ? "both" : "either") : caseRef ? "case" : "basis";
  if (place === "banner") {
    return {
      either: "Give the case reference or the legal basis before asking.",
      both: "Give the case reference and the legal basis before asking.",
      case: "Give the case reference before asking.",
      basis: "Give the legal basis before asking.",
    }[which];
  }
  if (config.mode !== "required") {
    return {
      either:
        "You may give the case reference or the legal basis of your queries. It is logged with every question.",
      both: "You may give the case reference or the legal basis of your queries. It is logged with every question.",
      case: "You may give the case reference of your queries. It is logged with every question.",
      basis: "You may give the legal basis of your queries. It is logged with every question.",
    }[which];
  }
  return {
    either:
      "Give the case reference or the legal basis of your queries. It is logged with every question.",
    both: "Give the case reference and the legal basis of your queries. It is logged with every question.",
    case: "Give the case reference of your queries. It is logged with every question.",
    basis: "Give the legal basis of your queries. It is logged with every question.",
  }[which];
}

/** The label of the button that opens the purpose dialog: what it asks for (B5). */
function purposeAction(config: AdapterPurposeConfig): string {
  const caseRef = config.fields.includes("case_ref");
  const basis = config.fields.includes("legal_basis");
  if (caseRef && basis)
    return config.require === "all"
      ? "Set the case reference and legal basis"
      : "Set the case reference or legal basis";
  return caseRef ? "Set the case reference" : "Set the legal basis";
}

/** How a case reference must look (B5): the box's example, and "digits only"
 *  when the box's pattern refuses the example with a letter in it. */
function caseRefHint(config: AdapterPurposeConfig, tm: (text: string) => string): string | null {
  const example = config.caseRefExample;
  if (!example) return null;
  const separators = Array.from(new Set(example.replace(/[0-9]/g, ""))).join(" ");
  let digits = false;
  if (config.caseRefPattern && /^[0-9]+(?:[^0-9\p{L}\s][0-9]+)+$/u.test(example)) {
    try {
      digits = !new RegExp(`^(?:${config.caseRefPattern})$`).test(example.replace(/[0-9]/, "A"));
    } catch {
      digits = false;
    }
  }
  return digits
    ? tm("Expected form: digits only, separated by {sep}, e.g. {example}")
        .replace("{sep}", separators)
        .replace("{example}", example)
    : tm("Expected form, e.g. {example}").replace("{example}", example);
}

/** Concept 5.2: what the following queries are for -- a case reference and/or a
 *  legal basis. Kept for this browser session and sent with every content
 *  query; the box logs it with each query. */
function PurposeDialog({
  config,
  value,
  onCancel,
  onSave,
}: {
  config: AdapterPurposeConfig;
  value: RequestPurpose;
  onCancel: () => void;
  onSave: (value: RequestPurpose) => void;
}) {
  const { tm } = useLang();
  const isAdmin = useIsAdmin();
  const [caseRef, setCaseRef] = useState(value.caseRef ?? "");
  const [legalBasis, setLegalBasis] = useState(value.legalBasis ?? "");
  const caseOk = (() => {
    if (!caseRef.trim() || !config.caseRefPattern) return true;
    try {
      return new RegExp(`^(?:${config.caseRefPattern})$`).test(caseRef.trim());
    } catch {
      return true; // the box checks it anyway
    }
  })();
  const askCase = config.fields.includes("case_ref");
  const caseHint = caseRefHint(config, tm);
  const askBasis = config.fields.includes("legal_basis");
  const missing = purposeIncomplete(config, { caseRef, legalBasis });
  const disabled = missing || !caseOk;
  const save = () => {
    if (!disabled)
      onSave({
        caseRef: askCase ? caseRef.trim() : "",
        legalBasis: askBasis ? legalBasis.trim() : "",
      });
  };

  return (
    <div
      className="fixed inset-0 z-[220] grid place-items-center bg-black/60 p-4 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onCancel();
      }}
    >
      <div
        className="w-full max-w-sm rounded-2xl border border-ink/10 p-4 shadow-2xl shadow-shade/60"
        style={{ backgroundColor: "var(--surface-1)" }}
        onKeyDown={(e) => {
          if (e.key === "Escape") onCancel();
          if (e.key === "Enter") save();
        }}
      >
        <div className="mb-1 flex items-center gap-2 text-[13px] font-semibold">
          <Scale className="h-4 w-4" style={{ color: ACCENT_TEXT }} />
          {tm("Purpose of the queries")}
        </div>
        <p className="mb-3 text-[12px] text-ink/60">{tm(purposeText(config, "dialog"))}</p>
        {askCase && (
          <>
            <label className="mb-1 block text-[11px] uppercase tracking-wider text-ink/45">
              {tm("Case reference")}
            </label>
            <input
              autoFocus
              value={caseRef}
              onChange={(e) => setCaseRef(e.target.value)}
              maxLength={64}
              placeholder={
                config.caseRefExample ? `${tm("e.g.")} ${config.caseRefExample}` : undefined
              }
              className={`mb-1 w-full rounded-lg border bg-shade/30 px-3 py-2 text-[13px] text-ink outline-none placeholder:text-ink/35 focus:border-ink/30 ${caseOk ? "border-ink/15" : "border-rose-400/60"}`}
            />
            <div className="mb-3 min-h-4 space-y-0.5 text-[11px]">
              {!caseOk && (
                <div className="text-rose-700 dark:text-rose-300">
                  {tm("The case reference does not have the expected form.")}
                </div>
              )}
              {caseHint && (
                <div className={caseOk ? "text-ink/50" : "text-rose-700 dark:text-rose-300"}>
                  {caseHint}
                </div>
              )}
            </div>
          </>
        )}
        {askCase && isAdmin && (
          <p className="mb-3 text-[11px] text-ink/50">
            {tm(
              "Administrator tip: the box can number cases automatically. Set it under Administration › Case numbers.",
            )}
          </p>
        )}
        {askBasis && (
          <label className="mb-1 block text-[11px] uppercase tracking-wider text-ink/45">
            {tm("Legal basis")}
          </label>
        )}
        {!askBasis ? null : config.legalBases.length ? (
          <select
            value={legalBasis}
            onChange={(e) => setLegalBasis(e.target.value)}
            className="mb-4 w-full rounded-lg border border-ink/15 bg-shade/30 px-3 py-2 text-[13px] text-ink outline-none focus:border-ink/30"
          >
            <option value="">—</option>
            {config.legalBases.map((basis) => (
              <option key={basis} value={basis}>
                {basis}
              </option>
            ))}
          </select>
        ) : (
          <input
            value={legalBasis}
            onChange={(e) => setLegalBasis(e.target.value)}
            maxLength={200}
            className="mb-4 w-full rounded-lg border border-ink/15 bg-shade/30 px-3 py-2 text-[13px] text-ink outline-none focus:border-ink/30"
          />
        )}
        <div className="flex justify-end gap-2">
          <button
            onClick={onCancel}
            className="rounded-lg border border-ink/10 px-3 py-1.5 text-xs text-ink/70 transition hover:bg-ink/5"
          >
            {tm("Cancel")}
          </button>
          <button
            onClick={save}
            disabled={disabled}
            className="rounded-lg px-3 py-1.5 text-xs font-medium disabled:opacity-50"
            style={{ backgroundColor: ACCENT, color: ON_ACCENT }}
          >
            {tm("Save")}
          </button>
        </div>
      </div>
    </div>
  );
}

/** Rename / delete a conversation. In-app rather than window.prompt/confirm:
 *  embedded in the ViVeSecBox iframe a native dialog is the host page's, not
 *  ours, and it cannot be localized or styled. */
function ThreadDialog({
  mode,
  title,
  onCancel,
  onConfirm,
}: {
  mode: "rename" | "delete";
  title: string;
  onCancel: () => void;
  onConfirm: (value: string) => void;
}) {
  const { tm } = useLang();
  const [value, setValue] = useState(title);
  const renaming = mode === "rename";
  const disabled = renaming && !value.trim();

  return (
    <div
      className="fixed inset-0 z-[70] grid place-items-center bg-black/60 p-4 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onCancel();
      }}
    >
      <div
        className="w-full max-w-sm rounded-2xl border border-ink/10 p-4 shadow-2xl shadow-shade/60"
        style={{ backgroundColor: "var(--surface-1)" }}
        onKeyDown={(e) => {
          if (e.key === "Escape") onCancel();
          if (e.key === "Enter" && !disabled) onConfirm(value);
        }}
      >
        <div className="mb-3 flex items-center gap-2 text-[13px] font-semibold">
          {renaming ? (
            <Pencil className="h-4 w-4" style={{ color: ACCENT_TEXT }} />
          ) : (
            <AlertTriangle className="h-4 w-4 text-rose-700 dark:text-rose-300" />
          )}
          {tm(renaming ? "Rename conversation" : "Delete conversation")}
        </div>

        {renaming ? (
          <>
            <label className="mb-1 block text-[11px] uppercase tracking-wider text-ink/45">
              {tm("Conversation name")}
            </label>
            <input
              autoFocus
              value={value}
              onChange={(e) => setValue(e.target.value)}
              className="mb-4 w-full rounded-lg border border-ink/15 bg-shade/30 px-3 py-2 text-[13px] text-ink outline-none focus:border-ink/30"
            />
          </>
        ) : (
          <p className="mb-4 text-[13px] text-ink/75">
            {tm("Delete this conversation? This cannot be undone.")}
            <span className="mt-2 block truncate text-ink/50">
              {title || tm("Untitled conversation")}
            </span>
          </p>
        )}

        <div className="flex justify-end gap-2">
          <button
            onClick={onCancel}
            className="rounded-lg border border-ink/10 px-3 py-1.5 text-xs text-ink/70 transition hover:bg-ink/5"
          >
            {tm("Cancel")}
          </button>
          <button
            autoFocus={!renaming}
            onClick={() => onConfirm(value)}
            disabled={disabled}
            className={`rounded-lg px-3 py-1.5 text-xs font-medium disabled:opacity-50 ${renaming ? "" : "bg-rose-400 text-[#071625]"}`}
            style={renaming ? { backgroundColor: ACCENT, color: ON_ACCENT } : undefined}
          >
            {tm(renaming ? "Save" : "Delete conversation")}
          </button>
        </div>
      </div>
    </div>
  );
}

function PreferencesMenu() {
  const { lang, setLang, tm } = useLang();
  const [open, setOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [companyOpen, setCompanyOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const panelId = useId();
  const closeMenu = useCallback(() => setOpen(false), []);
  useDismiss(open, closeMenu, ref);

  return (
    <div
      ref={ref}
      className="relative"
      onKeyDown={(e) => {
        if (e.key === "Escape" && open) trigger.current?.focus();
      }}
    >
      <button
        ref={trigger}
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-label={tm("Settings")}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        className="grid h-8 w-8 shrink-0 place-items-center rounded-full border border-ink/10 bg-ink/5 text-ink/85 transition hover:bg-ink/10"
        title={tm("Settings")}
      >
        <MoreVertical className="h-4 w-4" />
      </button>
      <AnimatePresence>
        {open && (
          <>
            <motion.div
              id={panelId}
              role="dialog"
              aria-label={tm("Settings")}
              initial={{ opacity: 0, y: -6, scale: 0.97 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: -6, scale: 0.97 }}
              transition={{ type: "spring", stiffness: 320, damping: 26 }}
              className="absolute right-0 z-50 mt-2 max-h-[calc(100dvh-5rem)] w-52 overflow-y-auto rounded-xl border border-ink/10 bg-surface-3 shadow-2xl shadow-shade/60"
            >
              <div className="px-3 pb-1 pt-2.5 text-[10.5px] uppercase tracking-wider text-ink/55">
                {tm("Language")}
              </div>
              {LANGS.map((l) => {
                const active = l.code === lang;
                return (
                  <button
                    key={l.code}
                    onClick={() => {
                      setLang(l.code as Lang);
                      setOpen(false);
                      trigger.current?.focus();
                    }}
                    className="flex w-full items-center gap-2 px-3 py-2.5 text-left text-[13px] text-ink/80 transition hover:text-brand-soft hover:bg-ink/5"
                  >
                    <span
                      className="w-7 shrink-0 font-semibold"
                      style={active ? { color: ACCENT_TEXT } : undefined}
                    >
                      {l.code}
                    </span>
                    <span className="flex-1 truncate text-ink/60">{l.native}</span>
                    {active && <Check className="h-3.5 w-3.5" style={{ color: ACCENT_TEXT }} />}
                  </button>
                );
              })}
              <ThemeMenuItems />
              <UserProfileMenuItems
                onOpen={() => {
                  setOpen(false);
                  setProfileOpen(true);
                }}
              />
              <CompanyInfoMenuItem
                onOpen={() => {
                  setOpen(false);
                  setCompanyOpen(true);
                }}
              />
            </motion.div>
          </>
        )}
      </AnimatePresence>
      {profileOpen && (
        <UserProfileDialog
          onClose={() => {
            setProfileOpen(false);
            trigger.current?.focus();
          }}
        />
      )}
      {companyOpen && (
        <CompanyInfoDialog
          onClose={() => {
            setCompanyOpen(false);
            trigger.current?.focus();
          }}
        />
      )}
    </div>
  );
}

/** The original document, fetched from the ViVeSecBox on demand.
 *
 *  Nothing is cached on the AI Box, so this is a live round trip over the ws-fs
 *  channel. Only formats we can render safely are put behind a blob: URL — an
 *  inline .html would run in this origin, so anything else is a download.
 */
function DocumentView({
  path,
  name,
  drive,
  page,
  terms,
}: {
  path: string;
  name: string;
  drive?: string;
  /** Page to open on for PDFs — the citation the user clicked. */
  page?: number;
  terms?: string[];
}) {
  const { tm } = useLang();
  const [state, setState] = useState<
    | { kind: "loading" }
    | { kind: "error"; message: string }
    | { kind: "pdf" | "image" | "download"; url: string }
    | { kind: "text"; body: string; truncated: boolean }
    | { kind: "preview"; text: string; tables: DocumentPreviewTable[]; truncated: boolean }
  >({ kind: "loading" });

  useEffect(() => {
    let objectUrl: string | null = null;
    let cancelled = false;
    setState({ kind: "loading" });
    const original = () =>
      openDriveDocument(path, drive).then(async (res) => {
        if (cancelled) return;
        if (!res.ok || !res.blob) {
          setState({ kind: "error", message: res.error ?? "the box did not return the file" });
          return;
        }
        const type = (res.contentType ?? "").split(";")[0].trim().toLowerCase();
        const buf = await res.blob.arrayBuffer();
        if (cancelled) return;
        const show = (kind: "pdf" | "image" | "download", mime: string) => {
          objectUrl = URL.createObjectURL(new Blob([buf], { type: mime }));
          setState({ kind, url: objectUrl });
        };
        if (type === "application/pdf") show("pdf", "application/pdf");
        else if (INLINE_IMAGE_TYPES.has(type)) show("image", type);
        else if (type === "text/plain") {
          const full = new TextDecoder().decode(buf);
          // A megabyte of log text would lock the tab up; say so rather than
          // silently showing a part of the document as if it were all of it.
          const truncated = full.length > TEXT_VIEW_LIMIT;
          setState({
            kind: "text",
            body: truncated ? full.slice(0, TEXT_VIEW_LIMIT) : full,
            truncated,
          });
        } else show("download", "application/octet-stream");
      });
    if (PREVIEW_EXTS.has(extensionOfName(name || path))) {
      // An office document: its text and tables, read on the box. When the box
      // cannot read it, the original is offered for download as before.
      void previewDriveDocument(path, drive).then((res) => {
        if (cancelled) return;
        if (res.ok) {
          setState({
            kind: "preview",
            text: res.text ?? "",
            tables: res.tables ?? [],
            truncated: res.truncated === true,
          });
        } else void original();
      });
    } else void original();
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [path, name, drive]);

  if (state.kind === "loading") {
    return (
      <div className="flex flex-1 flex-col items-center justify-center gap-2 p-6 text-[12.5px] text-ink/50">
        <Loader2 className="h-5 w-5 animate-spin" style={{ color: ACCENT_TEXT }} />
        {tm("Fetching the document from the ViVeSecBox…")}
      </div>
    );
  }

  if (state.kind === "error") {
    return (
      <div className="flex flex-1 flex-col items-center justify-center gap-2 p-6 text-center">
        <AlertTriangle className="h-5 w-5 text-amber-700 dark:text-amber-300" />
        <div className="text-[12.5px] text-ink/70">
          {tm("The ViVeSecBox did not hand over this document.")}
        </div>
        <div className="max-w-xs text-[11.5px] text-ink/40">{state.message}</div>
      </div>
    );
  }

  if (state.kind === "pdf") {
    return (
      <iframe
        // Remount on a new citation so the viewer actually jumps to the page.
        key={`${state.url}#${page ?? 1}`}
        src={`${state.url}#page=${page ?? 1}&view=FitH`}
        title={name}
        className="flex-1 border-0 bg-surface-3"
      />
    );
  }

  if (state.kind === "image") {
    return (
      <div className="vvs-scroll flex-1 overflow-auto bg-surface-0 p-3">
        <img src={state.url} alt={name} className="mx-auto max-w-full" />
      </div>
    );
  }

  if (state.kind === "preview") {
    return (
      <DocumentPreviewView
        path={path}
        name={name}
        drive={drive}
        text={state.text}
        tables={state.tables}
        truncated={state.truncated}
        terms={terms ?? []}
      />
    );
  }

  if (state.kind === "text") {
    return (
      <div className="vvs-scroll flex-1 overflow-auto p-3 sm:p-4">
        <div className="mx-auto max-w-3xl rounded-md bg-[#F6F4EE] p-4 sm:p-6 text-[12.5px] leading-relaxed text-[#0C1E31] shadow-2xl">
          <pre className="whitespace-pre-wrap break-words font-sans">
            <HighlightedText text={state.body} terms={terms ?? []} />
          </pre>
          {state.truncated && (
            <p className="mt-4 border-t border-black/10 pt-3 text-[11.5px] text-black/50">
              {tm("Only the first part of this document is shown here.")}
            </p>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-3 p-6 text-center">
      <FileText className="h-6 w-6 text-ink/40" />
      <div className="text-[12.5px] text-ink/70">
        {tm("This format cannot be shown in the browser.")}
      </div>
      <a
        href={state.url}
        download={name}
        className="inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-xs font-semibold"
        style={{ backgroundColor: ACCENT, color: ON_ACCENT }}
      >
        <Download className="h-3.5 w-3.5" /> {tm("Download")}
      </a>
    </div>
  );
}

function previewCell(value: unknown): string {
  if (value === null || value === undefined) return "";
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

/** An office document as the box read it: its tables (one tab each, a sheet of a
 *  workbook) and its text. The formatting of the original is not shown, so the
 *  original stays one click away. */
function DocumentPreviewView({
  path,
  name,
  drive,
  text,
  tables,
  truncated,
  terms,
}: {
  path: string;
  name: string;
  drive?: string;
  text: string;
  tables: DocumentPreviewTable[];
  truncated: boolean;
  terms: string[];
}) {
  const { tm } = useLang();
  const [active, setActive] = useState(0);
  const [shown, setShown] = useState(PREVIEW_ROW_STEP);
  const [downloading, setDownloading] = useState(false);
  const hasText = text.trim().length > 0;
  // The text is its own tab after the tables (a Word file's paragraphs).
  const tabs = [
    ...tables.map((t, i) => t.name || `${tm("Table")} ${i + 1}`),
    ...(hasText ? [tm("Text")] : []),
  ];
  const table = active < tables.length ? tables[active] : null;
  const columns = table
    ? Math.max(table.header.length, ...table.rows.slice(0, shown).map((row) => row.length))
    : 0;

  async function downloadOriginal() {
    setDownloading(true);
    try {
      const res = await openDriveDocument(path, drive);
      if (!res.ok || !res.blob) {
        toast.error(`${tm("Download failed")}: ${res.error ?? "?"}`);
        return;
      }
      const url = URL.createObjectURL(res.blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = name;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } finally {
      setDownloading(false);
    }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b border-ink/10 px-3 py-2 text-[11.5px] text-ink/60">
        <span className="min-w-0 flex-1">
          {tm("Simplified preview: the formatting of the original is not shown.")}
        </span>
        <button
          type="button"
          disabled={downloading}
          onClick={() => void downloadOriginal()}
          className="inline-flex shrink-0 items-center gap-1.5 rounded-lg px-2.5 py-1 text-[11px] font-semibold disabled:opacity-50"
          style={{ backgroundColor: ACCENT, color: ON_ACCENT }}
        >
          {downloading ? (
            <Loader2 className="h-3 w-3 animate-spin" />
          ) : (
            <Download className="h-3 w-3" />
          )}
          {tm("Download the original")}
        </button>
      </div>
      {tabs.length > 1 && (
        <div className="vvs-scroll flex shrink-0 gap-1 overflow-x-auto border-b border-ink/10 px-2 py-1.5">
          {tabs.map((label, i) => (
            <button
              key={`${i}-${label}`}
              type="button"
              onClick={() => {
                setActive(i);
                setShown(PREVIEW_ROW_STEP);
              }}
              className={`shrink-0 rounded-md px-2.5 py-1 text-[11.5px] transition ${
                i === active ? "bg-ink/[0.10] text-ink" : "text-ink/60 hover:bg-ink/5"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      )}
      <div className="vvs-scroll min-h-0 flex-1 overflow-auto p-3">
        {tabs.length === 0 ? (
          <div className="p-6 text-center text-[12.5px] text-ink/60">
            {tm("The document has no text or tables to show.")}
          </div>
        ) : table ? (
          <>
            <table className="border-collapse bg-[#F6F4EE] text-[12px] text-[#0C1E31]">
              <thead>
                <tr>
                  <th className="sticky top-0 border border-black/10 bg-[#E9E5DA] px-2 py-1 text-right font-normal text-black/40">
                    #
                  </th>
                  {Array.from({ length: columns }, (_, c) => (
                    <th
                      key={c}
                      className="sticky top-0 border border-black/10 bg-[#E9E5DA] px-2 py-1 text-left font-semibold"
                    >
                      <HighlightedText text={table.header[c] ?? ""} terms={terms} />
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {table.rows.slice(0, shown).map((row, r) => (
                  <tr key={r}>
                    <td className="border border-black/10 px-2 py-0.5 text-right text-black/40">
                      {table.rowNumbers[r] ?? r + 1}
                    </td>
                    {Array.from({ length: columns }, (_, c) => {
                      const value = row[c];
                      return (
                        <td
                          key={c}
                          className={`max-w-[28rem] whitespace-pre-wrap break-words border border-black/10 px-2 py-0.5 align-top ${
                            typeof value === "number" ? "text-right tabular-nums" : ""
                          }`}
                        >
                          <HighlightedText text={previewCell(value)} terms={terms} />
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="mt-2 flex flex-wrap items-center gap-2 text-[11.5px] text-ink/55">
              <span>
                {tm("{shown} of {total} rows")
                  .replace("{shown}", String(Math.min(shown, table.rows.length)))
                  .replace("{total}", String(table.rowsTotal || table.rows.length))}
              </span>
              {shown < table.rows.length && (
                <button
                  type="button"
                  onClick={() => setShown((n) => n + PREVIEW_ROW_STEP * 2)}
                  className="rounded-full border border-ink/15 px-2.5 py-0.5 text-[11px] font-semibold text-ink/75 hover:border-ink/30 hover:text-ink"
                >
                  {tm("Show more rows")}
                </button>
              )}
            </div>
          </>
        ) : (
          <div className="mx-auto max-w-3xl rounded-md bg-[#F6F4EE] p-4 text-[12.5px] leading-relaxed text-[#0C1E31] shadow-2xl sm:p-6">
            <pre className="whitespace-pre-wrap break-words font-sans">
              <HighlightedText text={text} terms={terms} />
            </pre>
          </div>
        )}
        {truncated && (
          <p className="mt-3 text-[11.5px] text-ink/50">
            {tm("Only the first part of this document is shown here.")}
          </p>
        )}
      </div>
    </div>
  );
}

function PdfPreviewPane({
  file,
  citation,
  evidence,
  drive,
  mode = "side",
  matchCount = 0,
  matchIndex = 0,
  onPrevMatch,
  onNextMatch,
  onToggleMode,
  onClose,
  onClearCitation,
  children,
}: {
  file: DriveFile;
  citation: Citation | null;
  /** Every passage the box retrieved from this document in the current answer. */
  evidence?: Citation[];
  /** Active drive, forwarded as the demo picker's hint. */
  drive?: string;
  mode?: "side" | "split";
  matchCount?: number;
  matchIndex?: number;
  onPrevMatch?: () => void;
  onNextMatch?: () => void;
  onToggleMode?: () => void;
  onClose: () => void;
  onClearCitation: () => void;
  children?: React.ReactNode;
}) {
  // The document itself stays on the ViVeSecBox: what the AI Box has is the
  // evidence it retrieved. The "Document" tab asks the box for the real file;
  // "Passages" shows exactly what the answer was grounded in.
  const [tab, setTab] = useState<"document" | "passages">("document");
  type Para = { page: number; heading?: string; text: string };
  const paras: Para[] = useMemo(() => {
    const fromEvidence = (evidence ?? [])
      .filter((c) => c.fileId === file.id && c.snippet)
      .map((c) => ({ page: c.page, text: c.snippet as string }));
    if (fromEvidence.length) return fromEvidence;
    if (citation?.snippet) return [{ page: citation.page, text: citation.snippet }];
    if (file.pages?.length) {
      return file.pages.flatMap((pg) =>
        pg.paragraphs.map((text) => ({ page: pg.num, heading: pg.heading, text })),
      );
    }
    if (file.preview?.length) return file.preview.map((text, i) => ({ page: i + 1, text }));
    return [];
  }, [file, citation, evidence]);
  const distinctPages = useMemo(
    () => Array.from(new Set(paras.map((p) => p.page))).sort((a, b) => a - b),
    [paras],
  );
  const totalPages = Math.max(distinctPages[distinctPages.length - 1] ?? 1, 1);
  const { tm } = useLang();
  const [page, setPage] = useState<number>(citation?.page ?? 1);
  const highlightRef = useRef<HTMLParagraphElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);

  // Sync page + scroll when a new citation arrives
  useEffect(() => {
    if (citation) setPage(citation.page);
  }, [citation?.fileId, citation?.page, citation?.label]);

  useEffect(() => {
    if (!citation) return;
    const id = window.setTimeout(() => {
      highlightRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
    }, 80);
    return () => window.clearTimeout(id);
  }, [citation, page]);

  const safePage = Math.min(Math.max(1, page), totalPages);
  const highlightedParaIdx = useMemo(() => {
    if (!citation) return -1;
    if (citation.snippet) {
      const idx = paras.findIndex((p) => p.text === citation.snippet);
      if (idx >= 0) return idx;
    }
    return paras.findIndex((p) => p.page === citation.page);
  }, [citation, paras]);

  const isSplit = mode === "split";

  return (
    <section
      className={`fixed inset-0 z-[60] flex h-[100dvh] flex-col lg:static lg:order-1 lg:z-auto lg:h-full animate-[fadeSlide_320ms_ease-out] ${
        isSplit ? "lg:w-3/5 lg:shrink-0" : "lg:min-w-0 lg:flex-1 lg:basis-0"
      }`}
      style={{ backgroundColor: "var(--surface-1)" }}
    >
      {/* Mobile drag handle — affordance for sheet-style dismissal */}
      <div className="flex justify-center pt-2 pb-1 lg:hidden">
        <button
          onClick={onClose}
          aria-label={tm("Close document viewer")}
          className="h-1.5 w-12 rounded-full bg-ink/20 active:bg-ink/40"
        />
      </div>
      <div className="flex items-center gap-2 border-b border-ink/5 px-3 py-2.5">
        <FileText className="h-4 w-4 text-rose-700 dark:text-rose-400" />
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-medium">{file.name}</div>
          <div className="text-[10.5px] text-ink/45">
            {isSplit ? "Split-screen viewer · linked to chat" : "Side preview · linked to chat"}
          </div>
        </div>
        {onToggleMode && (
          <button
            onClick={onToggleMode}
            className="hidden lg:grid h-7 w-7 place-items-center rounded-md hover:bg-ink/10"
            title={isSplit ? "Shrink to side preview" : "Expand to split view"}
          >
            <LayoutTemplate className="h-4 w-4 text-ink/60" />
          </button>
        )}
        <button
          onClick={onClose}
          className="grid h-7 w-7 place-items-center rounded-md hover:bg-ink/10"
        >
          <X className="h-4 w-4 text-ink/60" />
        </button>
      </div>

      <div className="flex items-center gap-1 border-b border-ink/5 px-3 py-1.5 text-[11.5px]">
        {(["document", "passages"] as const).map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={`rounded-md px-2.5 py-1 transition ${
              tab === t ? "bg-ink/[0.08] text-ink" : "text-ink/55 hover:text-ink"
            }`}
          >
            {t === "document" ? tm("Document") : tm("Retrieved passages")}
            {t === "passages" && paras.length > 0 && (
              <span className="ml-1 text-ink/40">{paras.length}</span>
            )}
          </button>
        ))}
      </div>

      {citation && (
        <div
          className="flex items-center gap-2 border-b border-ink/5 px-3 py-2 text-[11.5px]"
          style={{ backgroundColor: "rgba(204,255,0,0.06)" }}
        >
          <Link2 className="h-3.5 w-3.5" style={{ color: ACCENT_TEXT }} />
          <span className="text-ink/70">Jumped to</span>
          <span className="truncate font-medium" style={{ color: ACCENT_TEXT }}>
            {citation.label}
          </span>
          {typeof citation.score === "number" && (
            <span className="rounded-full border border-ink/10 bg-shade/30 px-1.5 py-0.5 text-[10px] text-ink/70">
              {citation.score}% match
            </span>
          )}
          <span className="ml-auto whitespace-nowrap text-ink/45">p. {citation.page}</span>
          <button
            onClick={onClearCitation}
            className="ml-1 grid h-5 w-5 place-items-center rounded hover:bg-ink/10"
          >
            <X className="h-3 w-3 text-ink/60" />
          </button>
        </div>
      )}

      {tab === "document" && (
        <DocumentView
          path={file.id}
          name={file.name}
          drive={drive}
          page={citation?.page}
          terms={citation?.terms}
        />
      )}

      {tab === "passages" && (
      <div ref={scrollRef} className="vvs-scroll relative flex-1 overflow-y-auto p-3 sm:p-4">
        <div
          className={`mx-auto rounded-md bg-[#F6F4EE] p-4 sm:p-6 text-[13px] leading-relaxed text-[#0C1E31] shadow-2xl ${isSplit ? "max-w-2xl" : "w-full lg:max-w-xl"}`}
        >
          <div className="mb-3 flex items-center justify-between border-b border-black/10 pb-2 text-[10px] uppercase tracking-wider text-black/50">
            <span className="truncate">{file.name}</span>
            <span>{paras.length ? tm("Retrieved passages") : ""}</span>
          </div>
          {paras.length === 0 && (
            <p className="py-6 text-center text-[12px] text-black/50">
              {tm(
                "The document stays on the ViVeSecBox — ask a question to see the passages the AI Box retrieved from it.",
              )}
            </p>
          )}
          {paras.map((p, i) => {
            const isHi = i === highlightedParaIdx;
            const showPageMarker = i === 0 || paras[i - 1].page !== p.page;
            return (
              <div key={i}>
                {showPageMarker && (
                  <div className="mb-2 mt-3 flex items-center gap-2 text-[10px] uppercase tracking-wider text-black/45">
                    <span className="rounded-sm bg-black/5 px-1.5 py-0.5">Page {p.page}</span>
                    {p.heading && <span className="font-semibold text-black/70">{p.heading}</span>}
                  </div>
                )}
                <p
                  ref={isHi ? highlightRef : undefined}
                  className={`mb-2.5 rounded-sm px-1.5 py-1.5 transition-colors ${isHi ? "ring-1" : ""}`}
                  style={
                    isHi
                      ? {
                          backgroundColor: "rgba(198,242,78,0.35)",
                          boxShadow: "inset 0 0 0 1px rgba(198,242,78,0.7)",
                        }
                      : undefined
                  }
                >
                  <HighlightedText text={p.text} terms={citation?.terms ?? []} />
                </p>
              </div>
            );
          })}
        </div>

        {/* Floating toolbar — safe-area inset for iOS home indicator */}
        <div
          className="pointer-events-none sticky mt-4 flex justify-center"
          style={{ bottom: "max(0.75rem, env(safe-area-inset-bottom))" }}
        >
          <div className="pointer-events-auto inline-flex items-center gap-1 rounded-full border border-ink/10 bg-surface-0/95 px-1.5 py-1 shadow-2xl shadow-shade/50 backdrop-blur">
            <button
              onClick={onPrevMatch}
              disabled={!matchCount || matchCount < 2}
              className="inline-flex items-center gap-1 rounded-full px-2.5 py-1.5 text-[11.5px] text-ink/80 hover:bg-ink/10 disabled:opacity-40"
              title={tm("Previous match")}
            >
              <ChevronLeft className="h-3.5 w-3.5" /> Prev
            </button>
            <span className="px-1.5 text-[11px] text-ink/45">
              {matchCount > 0 ? `${matchIndex + 1} / ${matchCount}` : "—"}
            </span>
            <button
              onClick={onNextMatch}
              disabled={!matchCount || matchCount < 2}
              className="inline-flex items-center gap-1 rounded-full px-2.5 py-1.5 text-[11.5px] text-ink/80 hover:bg-ink/10 disabled:opacity-40"
              title={tm("Next match")}
            >
              Next <ChevronRight className="h-3.5 w-3.5" />
            </button>
            <div className="mx-1 h-4 w-px bg-ink/10" />
            <button
              onClick={onClose}
              className="inline-flex items-center gap-1 rounded-full px-2.5 py-1.5 text-[11.5px] text-ink/80 hover:bg-ink/10"
              title={tm("Close viewer")}
            >
              <X className="h-3.5 w-3.5" /> Close
            </button>
          </div>
        </div>
      </div>
      )}

      {tab === "passages" && (
      <div className="flex items-center justify-between gap-2 border-t border-ink/5 px-3 py-2 text-[11.5px] text-ink/60">
        <button
          onClick={() => setPage((p) => Math.max(1, p - 1))}
          className="inline-flex items-center gap-1 rounded-md border border-ink/10 bg-ink/[0.04] px-2 py-1 hover:bg-ink/10 disabled:opacity-40"
          disabled={safePage <= 1}
        >
          <ArrowLeft className="h-3 w-3" /> Prev
        </button>
        <span className="inline-flex items-center gap-1.5">
          <ShieldCheck className="h-3 w-3" style={{ color: ACCENT_TEXT }} />
          Searched 100% locally on ViVeSecBox
        </span>
        <button
          onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
          className="inline-flex items-center gap-1 rounded-md border border-ink/10 bg-ink/[0.04] px-2 py-1 hover:bg-ink/10 disabled:opacity-40"
          disabled={safePage >= totalPages}
        >
          Next <ArrowRight className="h-3 w-3" />
        </button>
      </div>
      )}

      {children}
    </section>
  );
}

/* Highlight matching terms inside an arbitrary string */
function HighlightedText({ text, terms }: { text: string; terms: string[] }) {
  const clean = terms.filter((t) => t && t.length >= 2);
  if (!clean.length) return <>{text}</>;
  const escaped = clean.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const splitRe = new RegExp(`(${escaped.join("|")})`, "gi");
  const testRe = new RegExp(`^(?:${escaped.join("|")})$`, "i");
  const parts = text.split(splitRe);
  return (
    <>
      {parts.map((p, i) =>
        testRe.test(p) ? (
          <mark
            key={i}
            style={{ backgroundColor: ACCENT, color: ON_ACCENT, padding: "0 2px", borderRadius: 3 }}
          >
            {p}
          </mark>
        ) : (
          <span key={i}>{p}</span>
        ),
      )}
    </>
  );
}

/** The full ViVeSec logo at the guide's digital minimum (160 px visible); in the
 *  Matrix build the product's name, as the ViVeSec app around it shows the logo. */
function BrandLogo() {
  if (__AIBOX_BOOT_APP__) return <MatrixMark />;
  return <ThemeLogo visibleWidth={160} />;
}

function Avatar({ name }: { name: string }) {
  const initials = name
    .split(/[\s.]/)
    .filter(Boolean)
    .slice(0, 2)
    .map((s) => s[0])
    .join("")
    .toUpperCase();
  const palette = ["#3B82F6", "#10B981", "#F59E0B", "#EC4899", "#8B5CF6"];
  const color = palette[name.charCodeAt(0) % palette.length];
  return (
    <div
      className="grid h-8 w-8 shrink-0 place-items-center rounded-full text-[10px] font-bold text-white"
      style={{ backgroundColor: color }}
    >
      {initials}
    </div>
  );
}

function MessageView({
  msg,
  onToggleAction,
  onCitation,
  onUpdateSlide,
  onEdit,
  onOpenFile,
  onAsk,
  onAnalyze,
  onStop,
  inChat,
}: {
  msg: Message;
  onToggleAction: (aid: string) => void;
  onCitation: (c: Citation, siblings?: Citation[]) => void;
  onUpdateSlide: (sid: string, patch: Partial<Slide>) => void;
  onEdit: (patch: Record<string, unknown>) => void;
  onOpenFile: (id: string) => void;
  /** Sends a message as if typed (an ask-back option); absent outside the chat. */
  onAsk?: (text: string) => void;
  /** Starts the full analysis of a cited document; absent outside the chat. */
  onAnalyze?: (path: string) => void;
  /** Stops the box job a waiting answer belongs to. */
  onStop?: (jobId: string) => void;
  /** In the conversation the user's own message already states the request. */
  inChat?: boolean;
}) {
  const { t, tm } = useLang();
  if (msg.role === "system") {
    return (
      <div className="mx-auto max-w-md text-center text-[11px] leading-relaxed text-ink/45">
        {t.bannerLine1.split(`'${t.headerTitle}'`)[0]}
        <span className="text-ink/70">'{t.headerTitle}'</span>
        {t.bannerLine1.split(`'${t.headerTitle}'`)[1] ?? ""}
        <br />
        {t.bannerLine2}
      </div>
    );
  }

  if (msg.role === "user") {
    // Only the signed-in user produces user-role messages, so these are always "mine".
    return (
      <div className="flex flex-row-reverse gap-2.5">
        <Avatar name={msg.name} />
        <div className="flex max-w-[78%] flex-col items-end">
          <div className="mb-1 flex items-center gap-1.5">
            <span className="text-[12px] font-semibold" style={{ color: ACCENT_TEXT }}>
              {msg.name}
            </span>
            <span className="text-[11px] text-ink/40">{msg.ts}</span>
          </div>
          <div className="rounded-2xl px-3.5 py-2 text-[14px]" style={{ backgroundColor: PANEL }}>
            {msg.text}
          </div>
        </div>
      </div>
    );
  }

  // AI
  return (
    <div className="min-w-0">
      <div className="mb-1 flex items-center gap-1.5">
        <Sparkles className="h-3 w-3" style={{ color: ACCENT_TEXT }} />
        <span className="text-[12px] font-semibold" style={{ color: ACCENT_TEXT }}>
          {msg.name}
        </span>
        <span className="text-[11px] text-ink/40">{msg.ts}</span>
      </div>

      {msg.kind === "text" && (
        <div
          className={`max-w-[80%] rounded-2xl px-3.5 py-2 text-[14px] ${msg.tone === "error" ? "border border-rose-400/40 text-rose-800 dark:text-rose-100" : ""}`}
          style={{ backgroundColor: msg.tone === "error" ? "rgba(244,63,94,0.12)" : PANEL }}
        >
          {renderInline(msg.text)}
          {msg.retryAnalyze && onAnalyze && (
            <button
              onClick={() => onAnalyze(msg.retryAnalyze as string)}
              title={tm("Continues the analysis; the parts already read are not read again")}
              className="mt-2 flex items-center gap-1.5 rounded-md border border-ink/15 bg-ink/[0.04] px-2.5 py-1 text-[12px] text-ink/80 transition hover:border-ink/25 hover:bg-ink/[0.08] hover:text-ink"
            >
              <RotateCcw className="h-3.5 w-3.5" style={{ color: ACCENT_TEXT }} />
              {tm("Resume analysis")}
            </button>
          )}
        </div>
      )}

      {msg.kind === "thinking" && (
        <ThinkingBubble
          startedAt={msg.startedAt}
          stage={msg.stage}
          onStop={msg.jobId && onStop ? () => onStop(msg.jobId as string) : undefined}
          stopping={msg.stopping}
        />
      )}

      {msg.kind === "summary" && (
        <SummaryCard msg={msg} onToggle={onToggleAction} onEdit={onEdit} />
      )}
      {msg.kind === "report" && <ReportCard msg={msg} />}
      {msg.kind === "memo" && <MemoCard msg={msg} onEdit={onEdit} />}
      {msg.kind === "search" && (
        <SearchCard
          msg={msg}
          onCitation={onCitation}
          onOpenFile={onOpenFile}
          onAsk={onAsk}
          onAnalyze={onAnalyze}
          showQuery={!inChat}
        />
      )}
      {msg.kind === "deck" && (
        <DeckCard msg={msg} onUpdateSlide={onUpdateSlide} onCitation={onCitation} />
      )}
      {msg.kind === "file" && <FileInlineCard msg={msg} />}
      {msg.kind === "office_task" && <OfficeTaskCard jobId={msg.jobId} />}
      {msg.kind === "office_proposal" && (
        <ProposalCard
          proposal={msg.proposal}
          answerOnDismiss={msg.answerOnDismiss}
          sample={msg.sample}
        />
      )}
      {inChat && "officeOffer" in msg && msg.officeOffer && (
        <OfficeOffer
          query={msg.question ?? ""}
          offer={msg.officeOffer}
          sample={"sample" in msg ? msg.sample : undefined}
        />
      )}
      {inChat && "proposalNote" in msg && msg.proposalNote && (
        <ProposalNote note={msg.proposalNote} />
      )}
      {msg.kind === "data" && (
        <DataInsightCard
          insight={msg.insight}
          loading={!msg.insight && !msg.error}
          error={msg.error}
        />
      )}
    </div>
  );
}

/** The phase of a multi-step job (a full reading), or null for a plain one. A job
 *  waiting for the machine's GPU (35/5, M1-4) says so, with its place in turn. */
function stageLabel(
  tm: (text: string) => string,
  stage:
    | {
        phase?: string | null;
        done?: number;
        total?: number;
        queuePosition?: number | null;
        gpuWait?: AdapterJobProgress["gpuWait"];
      }
    | undefined,
): string | null {
  if (stage?.gpuWait) {
    return tm("The model is busy with other work – waiting in the queue (position {n})…").replace(
      "{n}",
      String(stage.gpuWait.position),
    );
  }
  switch (stage?.phase) {
    case "model_loading":
      return tm("Loading the language model – the first answer after a pause takes longer…");
    case "queued":
      return stage.queuePosition
        ? tm("Waiting in the queue (position {n}).").replace("{n}", String(stage.queuePosition))
        : tm("Waiting for the analysis slot…");
    case "collect":
      return tm("Collecting every matching passage…");
    case "read":
      return `${tm("Reading passages")} ${(stage.done ?? 0) + 1}/${stage.total ?? 0}`;
    case "condense":
      return `${tm("Condensing the findings")} ${(stage.done ?? 0) + 1}/${stage.total ?? 0}`;
    case "write":
      return tm("Writing the answer…");
    case "review":
      return tm("Full review: {done}/{n} files")
        .replace("{done}", String(stage.done ?? 0))
        .replace("{n}", String(stage.total ?? 0));
    case "investigate":
      return tm("Rebuilding the investigation…");
    case "person":
      return `${tm("Reading about person")} ${Math.min((stage.done ?? 0) + 1, stage.total ?? 0)}/${stage.total ?? 0}`;
    default:
      return null;
  }
}

/** Waiting state for a local answer. The elapsed counter is the honest part:
 *  it proves the request is still alive when generation takes a while. */
function ThinkingBubble({
  startedAt,
  stage,
  onStop,
  stopping,
}: {
  startedAt: number;
  stage?: AdapterJobProgress;
  onStop?: () => void;
  stopping?: boolean;
}) {
  const { tm } = useLang();
  const [elapsed, setElapsed] = useState(0);

  useEffect(() => {
    const tick = () => setElapsed(Math.floor((Date.now() - startedAt) / 1000));
    tick();
    const timer = setInterval(tick, 500);
    return () => clearInterval(timer);
  }, [startedAt]);

  return (
    <div
      className="inline-flex items-center gap-2.5 rounded-2xl px-3.5 py-2.5"
      style={{ backgroundColor: PANEL }}
      role="status"
      aria-live="polite"
    >
      <span className="flex items-center gap-1">
        {[0, 1, 2].map((i) => (
          <span
            key={i}
            className="vvs-think-dot h-1.5 w-1.5 rounded-full"
            style={{ backgroundColor: ACCENT, animationDelay: `${i * 160}ms` }}
          />
        ))}
      </span>
      <span className="vvs-think-label text-[13.5px]">
        {stopping ? tm("Stopping…") : (stageLabel(tm, stage) ?? tm("The local model is thinking…"))}
      </span>
      {elapsed >= 3 && (
        <span className="text-[11px] tabular-nums text-ink/35">
          {elapsed >= 60
            ? `${Math.floor(elapsed / 60)}:${String(elapsed % 60).padStart(2, "0")}`
            : `${elapsed}s`}
        </span>
      )}
      {onStop && elapsed >= 3 && !stopping && (
        <button
          type="button"
          onClick={onStop}
          title={tm("Stop")}
          aria-label={tm("Stop")}
          className="ml-1 grid h-6 w-6 place-items-center rounded-md text-ink/45 transition hover:bg-ink/[0.08] hover:text-ink"
        >
          <Square className="h-3 w-3 fill-current" />
        </button>
      )}
    </div>
  );
}

function renderInline(text: string) {
  return inlineSpans(text).map((s, i) =>
    s.kind === "bold" ? (
      <strong key={i} className="font-semibold text-ink">
        {renderCites(s.text)}
      </strong>
    ) : s.kind === "italic" ? (
      <em key={i}>{renderCites(s.text)}</em>
    ) : s.kind === "code" ? (
      <code key={i} className="rounded bg-ink/10 px-1 py-px font-mono text-[0.92em]">
        {s.text}
      </code>
    ) : (
      <span key={i}>{renderCites(s.text)}</span>
    ),
  );
}

/** The source cards of the answer being rendered: a "[#n]" marker in its text
 *  names one and brings it into view. Without it the marks are plain text. */
type CiteTarget = {
  /** The source's name, or null when the answer has no source of that number. */
  label: (rank: number) => string | null;
  open: (rank: number) => void;
};
const CiteContext = createContext<CiteTarget | null>(null);

/** The box's "[#n]" source markers as small superscript numbers. Their digits are
 *  drawn by CSS (data-n), so a copied selection or the page's text never glues
 *  them to the number or code before them ("118" + "48", X45); the box's checks
 *  still see the markers in the answer. */
function renderCites(text: string) {
  const parts = citationParts(text);
  if (parts.length === 1 && parts[0].kind === "text") return parts[0].text;
  return parts.map((p, i) =>
    p.kind === "text" ? <span key={i}>{p.text}</span> : <CiteMarks key={i} refs={p.refs} />,
  );
}

const CITE_DIGITS = "before:content-[attr(data-n)]";

function CiteMarks({ refs }: { refs: number[] }) {
  const { tm } = useLang();
  const target = useContext(CiteContext);
  return (
    <sup className="ml-0.5 select-none whitespace-nowrap font-normal" data-cite="">
      {refs.map((n) => {
        const name = target?.label(n) ?? null;
        if (!target || name === null) {
          return <span key={n} data-n={n} className={`mx-px text-ink/35 ${CITE_DIGITS}`} />;
        }
        return (
          <button
            key={n}
            type="button"
            onClick={() => target.open(n)}
            title={name}
            data-n={n}
            aria-label={tm("Source {n}: {name}").replace("{n}", String(n)).replace("{name}", name)}
            className={`mx-px rounded-[4px] bg-ink/[0.07] px-1 py-px font-medium leading-none text-ink/55 transition hover:bg-ink/15 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#8C49E9]/60 ${CITE_DIGITS}`}
          />
        );
      })}
    </sup>
  );
}

/** A plain answer laid out from its markdown: lists, the box's "> " notes and
 *  headings. With `onChoose` (an ask-back in the conversation) the options
 *  become buttons that send the chosen name, as if it had been typed. */
function AnswerBody({ text, onChoose }: { text: string; onChoose?: (text: string) => void }) {
  const blocks = answerBlocks(text);
  const choices = onChoose ? blocks.findIndex((b) => b.kind === "list") : -1;
  return (
    <div className="space-y-2 text-[13.5px] leading-relaxed text-ink/85">
      {blocks.map((b, i) => {
        if (b.kind === "list" && i === choices && onChoose) {
          return (
            <div key={i} className="flex flex-col items-start gap-1.5 pt-1">
              {b.items.map((item, j) => (
                <button
                  key={j}
                  onClick={() => onChoose(optionValue(item.text))}
                  className="rounded-lg border border-ink/15 bg-ink/[0.04] px-3 py-1.5 text-left text-[13px] text-ink/85 transition hover:border-brand-soft/50 hover:bg-ink/10"
                >
                  {/* No source buttons inside the option button. */}
                  <CiteContext.Provider value={null}>
                    {renderInline(item.text)}
                  </CiteContext.Provider>
                </button>
              ))}
            </div>
          );
        }
        if (b.kind === "list") {
          return (
            <ul key={i} className="space-y-1">
              {b.items.map((item, j) => (
                <li key={j} className={`flex gap-2 ${item.depth ? "pl-5" : ""}`}>
                  <span className="mt-[9px] h-1 w-1 shrink-0 rounded-full bg-ink/50" />
                  <span className="min-w-0">{renderInline(item.text)}</span>
                </li>
              ))}
            </ul>
          );
        }
        if (b.kind === "table") {
          return (
            <div key={i} className="overflow-x-auto rounded-lg border border-ink/10">
              <table className="w-full border-collapse text-left text-[12.5px]">
                <thead className="bg-ink/[0.05] text-ink">
                  <tr>
                    {b.head.map((cell, j) => (
                      <th key={j} className="px-2.5 py-1.5 font-semibold">
                        {renderInline(cell)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {b.rows.map((row, r) => (
                    <tr key={r} className="border-t border-ink/10 align-top">
                      {row.map((cell, j) => (
                        <td key={j} className="px-2.5 py-1.5">
                          {renderInline(cell)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        }
        if (b.kind === "note") {
          return (
            <div
              key={i}
              className="whitespace-pre-wrap rounded-lg border-l-2 px-3 py-2 text-[12.5px] text-ink/70"
              style={{ borderColor: ACCENT, backgroundColor: inkA(0.03) }}
            >
              {renderInline(b.text)}
            </div>
          );
        }
        if (b.kind === "heading") {
          return (
            <p key={i} className="font-semibold text-ink">
              {renderInline(b.text.replace(/\*\*/g, ""))}
            </p>
          );
        }
        if (b.kind === "code") {
          return (
            <pre
              key={i}
              className="overflow-x-auto rounded-lg bg-ink/[0.05] px-3 py-2 font-mono text-[12px] leading-relaxed text-ink/80"
            >
              {b.text}
            </pre>
          );
        }
        return (
          <p key={i} className="whitespace-pre-wrap">
            {renderInline(b.text)}
          </p>
        );
      })}
    </div>
  );
}

/* ----- Guided dialog (spec F1/F3/F5 UX logic) ----- */

/** One question at a time. Chat-launched answers are echoed into the
 *  transcript; quick-action answers stay in the results-column workflow. */
function WizardPanel({
  kind,
  step,
  stepIndex,
  stepCount,
  files,
  picked,
  onPick,
  onAnswer,
  onCancel,
}: {
  kind: WizardKind;
  step: WizardStep;
  stepIndex: number;
  stepCount: number;
  files: DriveFile[];
  picked: string[];
  onPick: (ids: string[]) => void;
  onAnswer: (patch: Partial<WizardState>, echo: string) => void;
  onCancel: () => void;
}) {
  const { tm } = useLang();
  const [text, setText] = useState("");
  const [elseMode, setElseMode] = useState(false);
  const [search, setSearch] = useState("");

  useEffect(() => {
    setText("");
    setElseMode(false);
    setSearch("");
  }, [step]);

  const shown = files.filter((f) =>
    `${f.name} ${f.folder ?? ""}`.toLowerCase().includes(search.toLowerCase()),
  );
  const pickedNames = picked.map((id) => files.find((f) => f.id === id)?.name ?? id).join(", ");

  const submitText = (key: keyof WizardState) => {
    const v = text.trim();
    if (!v) return;
    onAnswer({ [key]: v } as Partial<WizardState>, v);
  };

  const purposeOptions = PURPOSE_OPTIONS[kind] ?? [];
  const choiceOptions = CHOICE_OPTIONS[step];

  return (
    <div
      className="mx-auto mb-2 max-w-3xl overflow-hidden rounded-xl border bg-surface-3 shadow-xl"
      style={{ borderColor: `${ACCENT}44` }}
    >
      <div className="flex items-center gap-2 border-b border-ink/5 px-3 py-2">
        <Sparkles className="h-3.5 w-3.5" style={{ color: ACCENT_TEXT }} />
        <span className="text-[11px] uppercase tracking-wider text-ink/45">
          {tm(WIZARD_NOUN[kind])} · {tm("Step")} {stepIndex + 1}/{stepCount}
        </span>
        <button
          onClick={onCancel}
          className="ml-auto grid h-7 w-7 place-items-center rounded-full hover:bg-ink/10"
          aria-label={tm("Cancel")}
        >
          <X className="h-3.5 w-3.5 text-ink/50" />
        </button>
      </div>

      <div className="p-3">
        <div className="mb-2.5 text-[13px] text-ink/85">{tm(wizardQuestion(kind, step))}</div>

        {(step === "audience" ||
          step === "situation" ||
          step === "subject" ||
          step === "coverage" ||
          step === "keywords") && (
          <div className="flex gap-2">
            <input
              autoFocus
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") submitText(step);
              }}
              placeholder={tm(TEXT_PLACEHOLDER[step] ?? "")}
              className="flex-1 rounded-lg border border-ink/10 bg-shade/25 px-3 py-2 text-[13px] text-ink placeholder:text-ink/35 outline-none focus:border-ink/25"
            />
            <button
              onClick={() => submitText(step)}
              disabled={!text.trim()}
              className="rounded-lg px-3 py-2 text-xs font-semibold disabled:opacity-40"
              style={{ backgroundColor: ACCENT, color: ON_ACCENT }}
            >
              {tm("Continue")}
            </button>
          </div>
        )}

        {choiceOptions && (
          <div className="space-y-1.5">
            {choiceOptions.map((o) => (
              <button
                key={o}
                onClick={() => onAnswer({ [step]: o } as Partial<WizardState>, tm(o))}
                className="flex w-full items-center gap-2 rounded-lg border border-ink/10 bg-ink/[0.03] px-3 py-2 text-left text-[13px] text-ink/85 transition hover:border-ink/25 hover:bg-ink/[0.07]"
              >
                <ChevronRight className="h-3.5 w-3.5 shrink-0" style={{ color: ACCENT_TEXT }} />
                {tm(o)}
              </button>
            ))}
          </div>
        )}

        {step === "purpose" && (
          <div className="space-y-1.5">
            {!elseMode &&
              purposeOptions.map((p) => (
                <button
                  key={p}
                  onClick={() => onAnswer({ purpose: p }, tm(p))}
                  className="flex w-full items-center gap-2 rounded-lg border border-ink/10 bg-ink/[0.03] px-3 py-2 text-left text-[13px] text-ink/85 transition hover:border-ink/25 hover:bg-ink/[0.07]"
                >
                  <ChevronRight className="h-3.5 w-3.5 shrink-0" style={{ color: ACCENT_TEXT }} />
                  {tm(p)}
                </button>
              ))}
            {!elseMode && purposeOptions.length > 0 ? (
              <button
                onClick={() => setElseMode(true)}
                className="w-full rounded-lg border border-dashed border-ink/15 px-3 py-2 text-left text-[13px] text-ink/55 transition hover:text-ink/80"
              >
                {tm("Else — describe it yourself")}
              </button>
            ) : (
              <div className="flex gap-2">
                <input
                  autoFocus
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") submitText("purpose");
                  }}
                  placeholder={tm("Add the purpose to find the right context")}
                  className="flex-1 rounded-lg border border-ink/10 bg-shade/25 px-3 py-2 text-[13px] text-ink placeholder:text-ink/35 outline-none focus:border-ink/25"
                />
                <button
                  onClick={() => submitText("purpose")}
                  disabled={!text.trim()}
                  className="rounded-lg px-3 py-2 text-xs font-semibold disabled:opacity-40"
                  style={{ backgroundColor: ACCENT, color: ON_ACCENT }}
                >
                  {tm("Continue")}
                </button>
              </div>
            )}
          </div>
        )}

        {step === "sources" && (
          <div>
            <div className="mb-2 flex items-center gap-2 rounded-lg border border-ink/10 bg-shade/25 px-2.5 py-1.5">
              <Search className="h-3.5 w-3.5 text-ink/40" />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder={tm("Search the drive")}
                className="flex-1 bg-transparent text-[12.5px] text-ink placeholder:text-ink/35 outline-none"
              />
            </div>
            <div className="max-h-52 overflow-y-auto rounded-lg border border-ink/5">
              {shown.length === 0 && (
                <div className="px-3 py-3 text-[12px] text-ink/40">
                  {tm("No files on this drive.")}
                </div>
              )}
              {shown.map((f) => {
                const on = picked.includes(f.id);
                const Icon = fileIcon(f.type);
                return (
                  <button
                    key={f.id}
                    onClick={() =>
                      onPick(on ? picked.filter((x) => x !== f.id) : [...picked, f.id])
                    }
                    className="flex w-full items-center gap-2.5 border-b border-ink/5 px-2.5 py-2 text-left transition last:border-0 hover:bg-ink/5"
                  >
                    <span
                      className={`grid h-4 w-4 shrink-0 place-items-center rounded border ${on ? "" : "border-ink/20"}`}
                      style={on ? { backgroundColor: ACCENT, borderColor: ACCENT } : {}}
                    >
                      {on && <Check className="h-3 w-3 text-white" />}
                    </span>
                    <Icon className={`h-3.5 w-3.5 shrink-0 ${fileTint(f.type).split(" ")[0]}`} />
                    <span className="min-w-0 flex-1 truncate text-[12.5px] text-ink/85">
                      {f.name}
                    </span>
                    <span className="shrink-0 text-[10.5px] text-ink/35">{f.folder}</span>
                  </button>
                );
              })}
            </div>
            <div className="mt-2 flex items-center gap-2">
              <button
                onClick={() => onAnswer({ files: [] }, tm("Use the whole drive"))}
                className="rounded-lg border border-ink/10 px-3 py-1.5 text-xs text-ink/65 transition hover:bg-ink/10"
              >
                {tm("Use the whole drive")}
              </button>
              <button
                onClick={() => onAnswer({ files: picked }, pickedNames)}
                disabled={picked.length === 0}
                className="ml-auto rounded-lg px-3 py-1.5 text-xs font-semibold disabled:opacity-40"
                style={{ backgroundColor: ACCENT, color: ON_ACCENT }}
              >
                {tm("Use selected")} ({picked.length})
              </button>
            </div>
          </div>
        )}

        {step === "extra" && (
          <div>
            <textarea
              autoFocus
              rows={2}
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder={tm("Anything else the model should know (optional)")}
              className="w-full resize-none rounded-lg border border-ink/10 bg-shade/25 px-3 py-2 text-[13px] text-ink placeholder:text-ink/35 outline-none focus:border-ink/25"
            />
            <div className="mt-2 flex items-center gap-2">
              <button
                onClick={() => onAnswer({ extra: "" }, tm("No, nothing else"))}
                className="rounded-lg border border-ink/10 px-3 py-1.5 text-xs text-ink/65 transition hover:bg-ink/10"
              >
                {tm("No, nothing else")}
              </button>
              <button
                onClick={() => submitText("extra")}
                disabled={!text.trim()}
                className="ml-auto rounded-lg px-3 py-1.5 text-xs font-semibold disabled:opacity-40"
                style={{ backgroundColor: ACCENT, color: ON_ACCENT }}
              >
                {tm("Continue")}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

/* ----- Cards ----- */

/** C6 — the grounding evidence that must accompany every displayed output:
 *  confidence band + the adapter's audit footer (Score / Sources / Audit ID). */
function LiveFooter({ meta }: { meta: LiveMeta }) {
  const { tm } = useLang();
  const conf = meta.confidence;
  const tone =
    conf?.band === "green"
      ? { fill: "#a3e635", text: "text-lime-700 dark:text-lime-400" }
      : conf?.band === "amber"
        ? { fill: "#fbbf24", text: "text-amber-700 dark:text-amber-400" }
        : { fill: "#f87171", text: "text-red-700 dark:text-red-400" };
  if (!conf && !meta.audit?.length && !meta.auditId && !meta.profile) return null;
  return (
    <div className="mt-3 border-t border-ink/10 pt-2">
      <div className="flex flex-wrap items-center gap-2">
        {meta.profile && <span className="text-[11px] text-ink/60">{tm(meta.profile === "hybrid" ? "Hybrid" : "Grounded")}</span>}
        {conf && (
          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[10.5px] font-semibold ${tone.text}`}
            style={{ borderColor: `${tone.fill}55`, backgroundColor: `${tone.fill}15` }}
            title={tm("Confidence score (retrieval + generation)")}
          >
            <CircleDot className="h-2.5 w-2.5" /> {tm("Confidence")}: {conf.score}%
          </span>
        )}
        {meta.auditId && <FeedbackButtons meta={meta} />}
      </div>
      {!!meta.audit?.length && (
        <ul className="mt-2 space-y-0.5 text-[11px] leading-relaxed text-ink/55">
          {auditLines(meta.audit).map((line, i) => (
            <li key={i}>
              {line.kind === "sources" && `${tm("Sources")}: `}
              {line.kind === "audit" && `${tm("Audit ID")}: `}
              {line.kind === "sampling"
                ? `${tm("Sampling")}: ${line.text.replace(SAMPLING_TERMS, (w) => tm(w))}`
                : renderInline(line.text)}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** The down-vote failure taxonomy — maps onto the eval categories (retrieval
 *  miss / hallucination / refusal correctness / coverage / format). */
const FEEDBACK_REASONS: { key: string; label: string }[] = [
  { key: "wrong-source", label: "Wrong source" },
  { key: "ungrounded", label: "Made-up data" },
  { key: "unnecessary-refusal", label: "Should have answered" },
  { key: "incomplete", label: "Incomplete" },
  { key: "format", label: "Wrong format" },
];

/** The adapter keeps at most this many comment characters. */
const FEEDBACK_COMMENT_MAX = 2000;

/** Rate the answer (good / not good). Each click is stored on the box joined
 *  with the answer trace; a down-vote offers an optional reason refinement,
 *  and any vote can carry a free-text comment. The store is append-only and
 *  the last record per audit id wins, so every save resends the full state. */
function FeedbackButtons({ meta }: { meta: LiveMeta }) {
  const { tm } = useLang();
  const [rating, setRating] = useState<"up" | "down" | null>(null);
  const [reason, setReason] = useState<string | null>(null);
  const [comment, setComment] = useState("");
  const [draft, setDraft] = useState("");
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);

  async function rate(value: "up" | "down", why: string | null, note: string) {
    if (!meta.auditId) return false;
    const res = await sendFeedback({
      data: {
        auditId: meta.auditId,
        rating: value,
        reason: why ?? undefined,
        comment: note || undefined,
        question: meta.question,
        answer: meta.raw,
        drive: meta.feedbackDrive,
      },
    });
    if (!res.ok) {
      toast.error(tm("Could not save the feedback."));
      return false;
    }
    return true;
  }

  function onVote(value: "up" | "down") {
    if (rating) return;
    setRating(value);
    void rate(value, null, "").then((ok) => {
      if (!ok) setRating(null);
      else if (value === "up") toast.success(tm("Feedback saved on the AI Box."));
    });
  }

  function onReason(key: string) {
    setReason(key);
    void rate("down", key, comment).then((ok) => {
      if (ok) toast.success(tm("Feedback saved on the AI Box."));
      else setReason(null);
    });
  }

  function openComment() {
    setDraft(comment);
    setEditing(true);
  }

  async function saveComment() {
    if (!rating || saving) return;
    const note = draft.trim().slice(0, FEEDBACK_COMMENT_MAX);
    setSaving(true);
    const ok = await rate(rating, reason, note);
    setSaving(false);
    if (!ok) return;
    setComment(note);
    setEditing(false);
    toast.success(tm("Feedback saved on the AI Box."));
  }

  const voteBtn = (value: "up" | "down", Icon: typeof ThumbsUp, label: string) => (
    <button
      onClick={() => onVote(value)}
      disabled={rating !== null}
      title={tm(label)}
      aria-label={tm(label)}
      className={`inline-flex items-center rounded-full border px-1.5 py-0.5 transition ${
        rating === value
          ? "border-ink/30 text-ink"
          : "border-ink/10 text-ink/45 hover:text-ink/80 disabled:opacity-40"
      }`}
    >
      <Icon className="h-3 w-3" />
    </button>
  );

  return (
    <>
      <span className="ml-auto inline-flex flex-wrap items-center gap-1.5">
        {voteBtn("up", ThumbsUp, "Good answer")}
        {voteBtn("down", ThumbsDown, "Bad answer")}
        {rating === "down" && !reason && (
          <>
            <span className="text-[10.5px] text-ink/45">{tm("What was wrong?")}</span>
            {FEEDBACK_REASONS.map((r) => (
              <button
                key={r.key}
                onClick={() => onReason(r.key)}
                className="rounded-full border border-ink/10 px-2 py-0.5 text-[10.5px] text-ink/55 transition hover:bg-ink/10 hover:text-ink/85"
              >
                {tm(r.label)}
              </button>
            ))}
          </>
        )}
        {rating && !editing && (
          <button
            onClick={openComment}
            title={comment || undefined}
            className="inline-flex items-center gap-1 rounded-full border border-ink/10 px-2 py-0.5 text-[10.5px] text-ink/55 transition hover:bg-ink/10 hover:text-ink/85"
          >
            <MessageSquare className="h-3 w-3" />
            {tm(comment ? "Edit comment" : "Add comment")}
          </button>
        )}
      </span>
      {rating && editing && (
        <div className="basis-full">
          <textarea
            autoFocus
            rows={3}
            value={draft}
            maxLength={FEEDBACK_COMMENT_MAX}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
                e.preventDefault();
                void saveComment();
              } else if (e.key === "Escape") {
                setEditing(false);
              }
            }}
            placeholder={tm("Your comment on this answer (optional)")}
            aria-label={tm("Comment on the answer")}
            className="w-full resize-y rounded-lg border border-ink/10 bg-shade/25 px-3 py-2 text-[12.5px] text-ink placeholder:text-ink/35 outline-none focus:border-ink/25"
          />
          <div className="mt-1.5 flex items-center justify-end gap-2">
            <span className="mr-auto text-[10.5px] text-ink/40">
              {draft.length}/{FEEDBACK_COMMENT_MAX}
            </span>
            <button
              onClick={() => setEditing(false)}
              disabled={saving}
              className="rounded-lg px-3 py-1 text-[12px] text-ink/60 hover:bg-ink/10 disabled:opacity-40"
            >
              {tm("Cancel")}
            </button>
            <button
              onClick={() => void saveComment()}
              disabled={saving || draft.trim() === comment}
              className="rounded-lg px-3 py-1 text-[12px] font-semibold disabled:opacity-40"
              style={{ backgroundColor: ACCENT, color: ON_ACCENT }}
            >
              {saving ? tm("Saving…") : tm("Save")}
            </button>
          </div>
        </div>
      )}
    </>
  );
}

function CardShell({
  children,
  title,
  icon: Icon,
  editing,
  onToggleEdit,
}: {
  children: React.ReactNode;
  /** null hides the header strip entirely (the context already names the run). */
  title: string | null;
  icon: typeof Sparkles;
  editing?: boolean;
  onToggleEdit?: () => void;
}) {
  const { tm } = useLang();
  return (
    <div
      className="overflow-hidden rounded-2xl border border-ink/[0.07]"
      style={{ backgroundColor: PANEL }}
    >
      {(title !== null || onToggleEdit) && (
        <div className="flex items-center gap-2 border-b border-ink/[0.07] px-4 py-2.5">
          <Icon className="h-4 w-4" style={{ color: ACCENT_TEXT }} />
          <div className="min-w-0 flex-1 truncate text-[13px] font-semibold">
            {title === null ? "" : tm(title)}
          </div>
          {onToggleEdit && (
            <button
              onClick={onToggleEdit}
              className="inline-flex shrink-0 items-center gap-1 rounded-full border px-2 py-0.5 text-[10.5px] font-semibold transition"
              style={
                editing
                  ? { borderColor: ACCENT, color: ON_ACCENT, backgroundColor: ACCENT }
                  : { borderColor: inkA(0.15), color: inkText(0.7) }
              }
              title={tm("Edit this output before saving")}
            >
              {editing ? <Check className="h-3 w-3" /> : <Pencil className="h-3 w-3" />}
              {editing ? tm("Done") : tm("Edit")}
            </button>
          )}
        </div>
      )}
      <div className="p-4">{children}</div>
    </div>
  );
}

function SummaryCard({
  msg,
  onToggle,
  onEdit,
}: {
  msg: Extract<Message, { kind: "summary" }>;
  onToggle: (aid: string) => void;
  onEdit: (patch: Record<string, unknown>) => void;
}) {
  const [tab, setTab] = useState<"summary" | "actions" | "email">("summary");
  const [copied, setCopied] = useState(false);
  const [editing, setEditing] = useState(false);
  const { tm } = useLang();
  return (
    <CardShell
      title={msg.title}
      icon={ClipboardList}
      editing={editing}
      onToggleEdit={() => setEditing((v) => !v)}
    >
      <div className="mb-3 flex gap-1 rounded-lg bg-shade/30 p-1 text-[12px]">
        {(["summary", "actions", "email"] as const).map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={`flex-1 rounded-md px-2 py-1.5 transition ${tab === t ? "bg-ink/[0.08] text-ink" : "text-ink/55 hover:text-ink"}`}
          >
            {t === "summary"
              ? tm("Summary")
              : t === "actions"
                ? tm("Action Items")
                : tm("Follow-up Email")}
          </button>
        ))}
      </div>

      {tab === "summary" && (
        <ul className="space-y-2 text-[13.5px] text-ink/85">
          {msg.bullets.map((b, i) => (
            <li key={i} className="flex gap-2">
              <span
                className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full"
                style={{ backgroundColor: ACCENT }}
              />
              <EditableText
                editing={editing}
                multiline
                value={tm(b)}
                onChange={(v) =>
                  onEdit({ bullets: msg.bullets.map((x, idx) => (idx === i ? v : x)) })
                }
              />
            </li>
          ))}
        </ul>
      )}

      {tab === "actions" && (
        <ul className="space-y-1.5">
          {msg.actions.map((a) => (
            <li key={a.id}>
              <div className="group flex w-full items-center gap-3 rounded-lg px-2 py-2 text-left hover:bg-ink/[0.04]">
                <button
                  onClick={() => onToggle(a.id)}
                  className={`grid h-5 w-5 shrink-0 place-items-center rounded-md border transition ${a.done ? "" : "border-ink/20"}`}
                  style={a.done ? { backgroundColor: ACCENT, borderColor: ACCENT } : {}}
                  aria-label={tm("Toggle")}
                >
                  {a.done && <Check className="h-3.5 w-3.5 text-white" />}
                </button>
                <span
                  className={`flex-1 text-[13.5px] ${a.done ? "text-ink/40 line-through" : "text-ink/90"}`}
                >
                  <EditableText
                    editing={editing}
                    value={tm(a.text)}
                    onChange={(v) =>
                      onEdit({
                        actions: msg.actions.map((x) => (x.id === a.id ? { ...x, text: v } : x)),
                      })
                    }
                  />
                </span>
                <span className="text-[11px] text-ink/50">
                  <EditableText
                    editing={editing}
                    value={a.assignee}
                    onChange={(v) =>
                      onEdit({
                        actions: msg.actions.map((x) =>
                          x.id === a.id ? { ...x, assignee: v } : x,
                        ),
                      })
                    }
                  />
                </span>
              </div>
            </li>
          ))}
        </ul>
      )}

      {tab === "email" && (
        <div>
          {editing ? (
            <textarea
              value={msg.email}
              onChange={(e) => onEdit({ email: e.target.value })}
              rows={Math.min(18, Math.max(6, msg.email.split("\n").length))}
              className="w-full resize-y rounded-lg border border-ink/15 bg-shade/30 p-3 font-sans text-[12.5px] leading-relaxed text-ink outline-none focus:border-ink/30"
            />
          ) : (
            <pre className="whitespace-pre-wrap rounded-lg bg-shade/30 p-3 font-sans text-[12.5px] leading-relaxed text-ink/85">
              {tm(msg.email)}
            </pre>
          )}
          <div className="mt-3 flex gap-2">
            <button
              onClick={() => {
                navigator.clipboard?.writeText(msg.email);
                setCopied(true);
                setTimeout(() => setCopied(false), 1500);
              }}
              className="inline-flex items-center gap-1.5 rounded-lg border border-ink/10 bg-ink/[0.04] px-3 py-1.5 text-xs hover:bg-ink/10 transition"
            >
              <Copy className="h-3.5 w-3.5" /> {copied ? tm("Copied!") : tm("Copy to clipboard")}
            </button>
            <SaveToDriveButton
              variant="chip"
              text={msg.email}
              defaultName={saveName("follow-up-email")}
            />
          </div>
        </div>
      )}
      <div className="mt-3 flex">
        <SaveToDriveButton text={summaryMarkdown(msg)} defaultName={saveName("meeting-summary")} />
      </div>
      <LiveFooter meta={msg} />
    </CardShell>
  );
}

/** Summary -> markdown. Rebuilt from the card so manual edits are saved. */
function summaryMarkdown(msg: Extract<Message, { kind: "summary" }>): string {
  if (!msg.edited && msg.raw) return msg.raw;
  return [
    `# ${msg.title}`,
    "## Executive summary",
    ...msg.bullets.map((b) => `- ${b}`),
    "",
    "## Action items",
    ...msg.actions.map((a) => `- ${a.text} | ${a.assignee}`),
    "",
    "## Follow-up email",
    msg.email,
  ].join("\n");
}

function ReportCard({ msg }: { msg: Extract<Message, { kind: "report" }> }) {
  const { tm } = useLang();
  const toneCls = (t: "good" | "warn" | "bad") =>
    t === "good"
      ? "text-emerald-700 dark:text-emerald-400"
      : t === "warn"
        ? "text-amber-700 dark:text-amber-400"
        : "text-rose-700 dark:text-rose-400";
  const statusChip = (s: ReportTask["status"]) => {
    const map = {
      "On Track": "bg-emerald-400/15 text-emerald-700 dark:text-emerald-300",
      Delayed: "bg-rose-400/15 text-rose-700 dark:text-rose-300",
      "At Risk": "bg-amber-400/15 text-amber-700 dark:text-amber-300",
      Done: "bg-ink/10 text-ink/60",
    } as const;
    return (
      <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${map[s]}`}>{tm(s)}</span>
    );
  };
  return (
    <CardShell title={msg.title} icon={BarChart3}>
      {msg.metrics.length > 0 && (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {msg.metrics.map((m) => (
            <div key={m.label} className="rounded-lg bg-shade/25 p-3">
              <div className="text-[10.5px] uppercase tracking-wider text-ink/45">
                {tm(m.label)}
              </div>
              <div className={`mt-1 text-lg font-semibold ${toneCls(m.tone)}`}>{m.value}</div>
            </div>
          ))}
        </div>
      )}
      {!!msg.narrative?.length && (
        <div className="mt-3 space-y-1.5 text-[13px] leading-relaxed text-ink/75">
          {msg.narrative.map((n, i) => (
            <p key={i}>{renderInline(n)}</p>
          ))}
        </div>
      )}
      <div className="mt-3 divide-y divide-ink/5 rounded-lg border border-ink/5">
        {msg.tasks.map((t) => (
          <div key={t.id} className="flex items-center gap-3 px-3 py-2.5">
            <div className="grid h-7 w-7 place-items-center rounded-full bg-ink/10 text-[10px] font-bold">
              {t.owner}
            </div>
            <div className="flex-1 text-[13.5px]">{tm(t.title)}</div>
            {statusChip(t.status)}
          </div>
        ))}
      </div>
      <div className="mt-3 flex">
        <SaveToDriveButton
          text={
            msg.raw ??
            `# ${msg.title}\n\n${msg.metrics.map((m) => `- ${m.label}: ${m.value}`).join("\n")}\n\n${msg.tasks.map((t) => `- ${t.title} | ${t.owner} | ${t.status}`).join("\n")}\n`
          }
          defaultName={saveName("report")}
        />
      </div>
      <LiveFooter meta={msg} />
    </CardShell>
  );
}

function MemoCard({
  msg,
  onEdit,
}: {
  msg: Extract<Message, { kind: "memo" }>;
  onEdit: (patch: Record<string, unknown>) => void;
}) {
  const { tm } = useLang();
  const [editing, setEditing] = useState(false);
  return (
    <CardShell
      title={msg.title}
      icon={StickyNote}
      editing={editing}
      onToggleEdit={() => setEditing((v) => !v)}
    >
      {editing ? (
        <>
          <input
            value={msg.title}
            onChange={(e) => onEdit({ title: e.target.value })}
            className="mb-2 w-full rounded-lg border border-ink/15 bg-shade/30 px-3 py-2 text-[13px] font-semibold text-ink outline-none focus:border-ink/30"
          />
          <textarea
            value={msg.body}
            onChange={(e) => onEdit({ body: e.target.value })}
            rows={Math.min(28, Math.max(8, msg.body.split("\n").length))}
            className="w-full resize-y rounded-lg border border-ink/15 bg-shade/30 p-3 font-sans text-[13px] leading-relaxed text-ink outline-none focus:border-ink/30"
          />
        </>
      ) : (
        <pre className="whitespace-pre-wrap rounded-lg bg-shade/25 p-3 font-sans text-[13px] leading-relaxed text-ink/85">
          {tm(msg.body)}
        </pre>
      )}
      <div className="mt-3 flex flex-wrap gap-2">
        <SaveToDriveButton
          variant="chip"
          text={msg.edited || !msg.raw ? `# ${msg.title}\n\n${msg.body}` : msg.raw}
          defaultName={saveName("memo")}
        />
        <button
          className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium"
          style={{ backgroundColor: ACCENT, color: ON_ACCENT }}
        >
          <Mail className="h-3.5 w-3.5" /> {tm("Send for approval")}
        </button>
      </div>
      <LiveFooter meta={msg} />
    </CardShell>
  );
}

// C7 — Save a generated output to the ViVeSecBox drive over the adapter's ws-fs
// channel (B6). On permission/no-channel the AIBox keeps a session copy and we
// fall back to a browser download of that stored copy. Shared by every card
// that produces a saveable document.
function SaveToDriveButton({
  text,
  defaultName,
  variant = "subtle",
  formats = ["pdf", "docx", "md"],
  defaultFormat,
  requested,
  title,
  answer = false,
  sources,
}: {
  text: string;
  defaultName: string;
  variant?: "subtle" | "chip";
  /** Offered output formats; the adapter (docgen.py) renders them. */
  formats?: SaveFormat[];
  defaultFormat?: SaveFormat;
  /** The format the request names: preselected, and said so in the dialog. */
  requested?: SaveFormat;
  title?: string;
  /** A chat answer: the adapter drops its opening courtesy line. */
  answer?: boolean;
  /** The answer's source cards: the document keeps its "[n]" marks and lists them. */
  sources?: SaveSource[];
}) {
  const { tm, lang } = useLang();
  const { drive, reveal } = useDrive();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState(defaultName);
  const [fmt, setFmt] = useState<SaveFormat>(defaultFormat ?? formats[0]);
  const [saving, setSaving] = useState(false);
  const [result, setResult] = useState<{
    path?: string;
    where?: string;
    name: string;
    downloaded: boolean;
    format: SaveFormat;
  } | null>(null);

  async function handleSave() {
    setSaving(true);
    try {
      const res = await saveToDrive({
        data: {
          name: withExtension(name, fmt),
          text,
          format: fmt,
          title,
          drive: drive || undefined,
          lang,
          kind: answer ? "answer" : undefined,
          sources: sources?.length ? sources : undefined,
        },
      });
      if (!res.ok) throw new Error(res.error || "save failed");
      if (res.transferred) {
        const where = savedWhere(res.path ?? res.name, res, drive);
        toast.success(
          tm("Saved to {path} as {format}.")
            .replace("{path}", where)
            .replace("{format}", FORMAT_NAME[fmt]),
        );
        setResult({ path: res.path, where, name: res.name, downloaded: false, format: fmt });
      } else if (res.canDownload) {
        toast.info(
          res.reason === "permission"
            ? tm("No write permission on the drive — downloading the AIBox copy instead.")
            : res.reason === "no-drive"
              ? tm(
                  "The app was not opened from a ViVeSecBox room with a drive — downloading the AIBox copy instead.",
                )
              : res.reason === "no-channel"
                ? tm("ViVeSecBox not connected — downloading the AIBox copy instead.")
                : `${saveReasonText(res.reason || "", tm)} ${tm("The file can be downloaded here.")}`,
        );
        await downloadStoredFile(res.name, drive);
        setResult({ name: res.name, downloaded: true, format: fmt });
      } else {
        toast.error(`${tm("Save failed")}: ${res.reason || res.error || "?"}`);
      }
      notifyGeneratedFilesChanged();
      setOpen(false);
    } catch (err) {
      toast.error(`${tm("Save failed")}: ${err instanceof Error ? err.message : "?"}`);
    } finally {
      setSaving(false);
    }
  }

  const cls =
    variant === "chip"
      ? "inline-flex items-center gap-1.5 rounded-lg border border-ink/10 bg-ink/[0.04] px-3 py-1.5 text-xs transition hover:bg-ink/10 disabled:opacity-50"
      : "ml-auto inline-flex items-center gap-1.5 rounded-full border border-ink/15 px-2.5 py-1 text-[10.5px] font-semibold text-ink/75 transition hover:border-ink/30 hover:text-ink disabled:opacity-50";

  return (
    <>
      <button
        onClick={() => {
          const initial =
            requested && formats.includes(requested) ? requested : (defaultFormat ?? formats[0]);
          setFmt(initial);
          setName(withExtension(defaultName, initial));
          setOpen(true);
        }}
        disabled={saving}
        className={cls}
        title={tm("Save this answer to the ViVeSecBox drive")}
      >
        <Save
          className={variant === "chip" ? "h-3.5 w-3.5" : "h-3 w-3"}
          style={{ color: ACCENT_TEXT }}
        />
        {saving ? tm("Saving…") : tm("Save to drive")}
      </button>

      {/* Confirmation stays on the card: the user can see the save happened. */}
      {result && (
        <div className="mt-2 flex w-full items-center gap-1.5 text-[11px] text-ink/60">
          <Check className="h-3 w-3 shrink-0" style={{ color: ACCENT_TEXT }} />
          <span className="truncate">
            {result.downloaded
              ? `${tm("Downloaded from the AI Box")}: ${result.name}`
              : tm("Saved to {path} as {format}.")
                  .replace("{path}", result.where ?? result.name)
                  .replace("{format}", FORMAT_NAME[result.format])}
          </span>
          {result.path && reveal && (
            <button
              type="button"
              onClick={() => reveal(result.path as string)}
              className="ml-1 shrink-0 rounded-full border border-ink/15 px-2 py-0.5 text-[10.5px] font-semibold text-ink/75 transition hover:border-ink/30 hover:text-ink"
            >
              {tm("Open on the drive")}
            </button>
          )}
        </div>
      )}

      {open && (
        <SaveDialog
          name={name}
          setName={setName}
          fmt={fmt}
          setFmt={(f) => {
            setFmt(f);
            setName((n) => withExtension(n, f));
          }}
          formats={formats}
          requested={requested && formats.includes(requested) ? requested : undefined}
          saving={saving}
          onCancel={() => setOpen(false)}
          onSave={() => void handleSave()}
        />
      )}
    </>
  );
}

const FORMAT_LABEL: Record<SaveFormat, string> = {
  pdf: "PDF",
  docx: "Word (.docx)",
  pptx: "PowerPoint (.pptx)",
  xlsx: "Excel (.xlsx)",
  md: "Markdown (.md)",
  txt: "Plain text (.txt)",
};

/** The short name of a format, for the confirmation of a save. */
const FORMAT_NAME: Record<SaveFormat, string> = {
  pdf: "PDF",
  docx: "DOCX",
  pptx: "PPTX",
  xlsx: "XLSX",
  md: "MD",
  txt: "TXT",
};

const FORMAT_EXT: Record<SaveFormat, string> = {
  pdf: ".pdf",
  docx: ".docx",
  pptx: ".pptx",
  xlsx: ".xlsx",
  md: ".md",
  txt: ".txt",
};

/** Mirrors adapter/docgen.py with_extension, so the dialog shows the name the
 *  file will actually be saved under. */
function withExtension(name: string, fmt: SaveFormat): string {
  let base = (name || "").trim() || "document";
  for (const ext of Object.values(FORMAT_EXT)) {
    if (base.toLowerCase().endsWith(ext)) {
      base = base.slice(0, -ext.length);
      break;
    }
  }
  return base + FORMAT_EXT[fmt];
}

function SaveDialog({
  name,
  setName,
  fmt,
  setFmt,
  formats,
  requested,
  saving,
  onCancel,
  onSave,
}: {
  name: string;
  setName: (v: string) => void;
  fmt: SaveFormat;
  setFmt: (f: SaveFormat) => void;
  formats: SaveFormat[];
  requested?: SaveFormat;
  saving: boolean;
  onCancel: () => void;
  onSave: () => void;
}) {
  const { tm } = useLang();
  return (
    <div
      className="fixed inset-0 z-[70] grid place-items-center bg-black/60 p-4 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
    >
      <div
        className="w-full max-w-sm rounded-2xl border border-ink/10 p-4 shadow-2xl shadow-shade/60"
        style={{ backgroundColor: "var(--surface-1)" }}
      >
        <div className="mb-3 flex items-center gap-2 text-[13px] font-semibold">
          <Save className="h-4 w-4" style={{ color: ACCENT_TEXT }} />
          {tm("Save to drive")}
        </div>

        <label className="mb-1 block text-[11px] uppercase tracking-wider text-ink/45">
          {tm("File name")}
        </label>
        <input
          autoFocus
          value={name}
          onChange={(e) => setName(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && name.trim() && !saving) onSave();
            if (e.key === "Escape") onCancel();
          }}
          className="mb-3 w-full rounded-lg border border-ink/15 bg-shade/30 px-3 py-2 text-[13px] text-ink outline-none focus:border-ink/30"
        />

        <div className="mb-1 text-[11px] uppercase tracking-wider text-ink/45">{tm("Format")}</div>
        {requested && (
          <div className="mb-1.5 text-[11.5px] text-ink/60">
            {tm("Asked for in the request: {format}").replace("{format}", FORMAT_NAME[requested])}
          </div>
        )}
        <div className="mb-4 flex flex-wrap gap-1.5">
          {formats.map((f) => (
            <button
              key={f}
              onClick={() => setFmt(f)}
              className={`rounded-lg border px-2.5 py-1.5 text-[12px] transition ${
                f === fmt
                  ? "border-ink/30 bg-ink/[0.10] text-ink"
                  : "border-ink/10 text-ink/60 hover:bg-ink/5"
              }`}
            >
              {FORMAT_LABEL[f]}
            </button>
          ))}
        </div>

        <div className="flex justify-end gap-2">
          <button
            onClick={onCancel}
            className="rounded-lg border border-ink/10 px-3 py-1.5 text-xs text-ink/70 transition hover:bg-ink/5"
          >
            {tm("Cancel")}
          </button>
          <button
            onClick={onSave}
            disabled={saving || !name.trim()}
            className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium disabled:opacity-50"
            style={{ backgroundColor: ACCENT, color: ON_ACCENT }}
          >
            {saving ? tm("Saving…") : tm("Save to drive")}
          </button>
        </div>
      </div>
    </div>
  );
}

/** Fetch a session-stored generated file and hand it to the browser. */
async function downloadStoredFile(name: string, drive?: string) {
  const dl = await downloadGenerated({ data: { name, drive: drive || undefined } });
  if (!dl.ok || !dl.contentB64) return false;
  const bytes = Uint8Array.from(atob(dl.contentB64), (ch) => ch.charCodeAt(0));
  const url = URL.createObjectURL(
    new Blob([bytes], { type: dl.contentType || "application/octet-stream" }),
  );
  const a = document.createElement("a");
  a.href = url;
  a.download = dl.name;
  a.click();
  URL.revokeObjectURL(url);
  return true;
}

/** The generated-files list lives in the drive panel while saves happen on the
 *  cards, so a save pings the panel instead of threading state through it. */
const generatedFilesListeners = new Set<() => void>();
function notifyGeneratedFilesChanged() {
  generatedFilesListeners.forEach((fn) => fn());
}

/** Date-stamped default filename for a saved output (the adapter appends the
 *  extension of the chosen format). The date is the local one: the ISO date of
 *  the UTC clock was the day before between midnight and 1-2 am. The name is
 *  `YYYY-MM-DD HH-MM <title>` (the time keeps two answers of a day apart: the
 *  ViVeSecBox would add a random suffix to the second). The title is the
 *  conversation's, else the answer's own first heading; never the question's
 *  words. With neither, a generic name. */
function saveName(prefix: string, answer?: string, title?: string) {
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  const day = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
  const time = `${pad(now.getHours())}-${pad(now.getMinutes())}`;
  const heading = (answer ?? "").match(/^\s{0,3}#{1,3}\s+(.+?)\s*#*\s*$/m)?.[1] ?? "";
  const short = nameTitle(title) || nameTitle(heading.replace(/[*_`]+/g, ""));
  return short ? `${day} ${time} ${short}` : `${prefix}-${day}-${time}`;
}

/** A title as a file-name part: free of forbidden characters and of a cut-off
 *  ellipsis, at most 60 characters, cut at a word end. */
function nameTitle(raw?: string) {
  const cleaned = (raw ?? "")
    // eslint-disable-next-line no-control-regex
    .replace(/[\\/:*?"<>|\x00-\x1f\x7f]+|…|\.{3,}/g, " ")
    .split(/\s+/)
    .filter(Boolean)
    .join(" ");
  const space = cleaned.slice(0, 60).lastIndexOf(" ");
  return (
    cleaned.length <= 60 || cleaned[60] === " " || space < 30
      ? cleaned.slice(0, 60)
      : cleaned.slice(0, space)
  )
    .replace(/[ .]+$/, "")
    .replace(/^[ .]+/, "");
}
function SearchCard({
  msg,
  onCitation,
  onOpenFile,
  onAsk,
  onAnalyze,
  showQuery,
}: {
  msg: Extract<Message, { kind: "search" }>;
  onCitation: (c: Citation, siblings?: Citation[]) => void;
  onOpenFile: (id: string) => void;
  onAsk?: (text: string) => void;
  onAnalyze?: (path: string) => void;
  showQuery: boolean;
}) {
  const { tm } = useLang();
  const office = useOffice();
  const { conversationTitle } = useDrive();
  const { body: answerBody } = splitAuditFooter(msg.answer);
  const [showAllSources, setShowAllSources] = useState(false);
  // Only the best passage is shown up front: with 8-10 hits the evidence list
  // outgrew the answer itself and buried it.
  const visibleCitations = showAllSources ? msg.citations : msg.citations.slice(0, 1);
  const hiddenCount = msg.citations.length - visibleCitations.length;
  // A "[#n]" mark in the answer brings its source card into view and lights it up.
  const [flash, setFlash] = useState<{ rank: number; at: number } | null>(null);
  const sourceEls = useRef(new Map<number, HTMLElement>());
  const sourceRef = (rank?: number) => (el: HTMLElement | null) => {
    if (!rank) return;
    if (el) sourceEls.current.set(rank, el);
    else sourceEls.current.delete(rank);
  };
  const companyLabel = tm("Company profile – approved by an administrator");
  const ownLabel = tm("Own profile – provided by the user");
  const profileLabel = (origin?: string) =>
    origin === "company-profile" ? companyLabel : origin === "user-profile" ? ownLabel : null;
  const citeTarget = useMemo<CiteTarget>(
    () => ({
      label: (rank) => {
        const c = msg.citations.find((x) => x.rank === rank);
        return c
          ? c.origin === "company-profile"
            ? companyLabel
            : c.origin === "user-profile"
              ? ownLabel
              : c.label
          : null;
      },
      open: (rank) => {
        const index = msg.citations.findIndex((x) => x.rank === rank);
        if (index < 0) return;
        if (index > 0) setShowAllSources(true);
        setFlash({ rank, at: Date.now() });
      },
    }),
    [msg.citations, companyLabel, ownLabel],
  );
  useEffect(() => {
    if (!flash) return;
    const el = sourceEls.current.get(flash.rank);
    el?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    el?.focus({ preventScroll: true });
    const timer = setTimeout(() => setFlash(null), 1800);
    return () => clearTimeout(timer);
  }, [flash]);
  const flashing = (rank?: number) =>
    rank && flash?.rank === rank ? " ring-2 ring-[#8C49E9]/60" : "";
  // Which drive a passage came from matters once the scope spans several
  // drives or an answer mixes them; on a single-drive box it would be noise.
  const driveLabel = useDriveLabel();
  const crossDrive =
    new Set(
      msg.citations
        .filter((c) => c.fileId)
        .map((c) => driveNameOf(c.fileId))
        .filter(Boolean),
    ).size > 1;
  const citationDrive = (path: string) => driveLabel(path) || (crossDrive ? driveNameOf(path) : "");
  // The exported answer lists its sources as the cards show them (34/5).
  const saveSources: SaveSource[] = msg.citations.flatMap((c) =>
    c.rank
      ? [
          {
            rank: c.rank,
            label: profileLabel(c.origin) ?? c.label,
            where: profileLabel(c.origin)
              ? undefined
              : sourceWhere(c.fileId, citationDrive(c.fileId)),
            page: c.page > 0 ? c.page : undefined,
          },
        ]
      : [],
  );
  // The card icon already says "search"; repeating the "/search" prefix does not.
  const term = msg.query.replace(/^\/\w+\s*/, "").trim();

  return (
    <CardShell
      title={showQuery ? (term ? `Search · "${term}"` : "Search") : null}
      icon={SearchIcon}
    >
      {!!msg.fileHits?.length && (
        <div className="mb-3 rounded-xl border border-ink/10 bg-shade/20 p-2.5">
          <div className="mb-1.5 flex items-center gap-1.5 text-[10.5px] uppercase tracking-wider text-ink/45">
            <FileText className="h-3 w-3" style={{ color: ACCENT_TEXT }} />
            {tm("Matching file names")} ({msg.fileHits.length})
          </div>
          <div className="flex flex-wrap gap-1.5">
            {msg.fileHits.map((f) => {
              const Icon = fileIcon(f.type);
              return (
                <button
                  key={f.id}
                  onClick={() => onOpenFile(f.id)}
                  title={f.folder ? `${f.folder}/${f.name}` : f.name}
                  className="inline-flex max-w-full items-center gap-1.5 rounded-lg border border-ink/10 bg-ink/[0.04] px-2 py-1 text-[11.5px] text-ink/80 transition hover:border-ink/25 hover:bg-ink/10"
                >
                  <Icon className={`h-3 w-3 shrink-0 ${fileTint(f.type).split(" ")[0]}`} />
                  <span className="truncate">{f.name}</span>
                  <DriveTag path={f.id} />
                </button>
              );
            })}
          </div>
        </div>
      )}
      {msg.sample && (
        <div
          className="mb-2 inline-flex max-w-full items-center gap-1.5 rounded-full border border-ink/10 bg-ink/[0.04] px-2 py-0.5 text-[11px] text-ink/65"
          title={msg.sample}
        >
          <LayoutTemplate className="h-3 w-3 shrink-0" style={{ color: ACCENT_TEXT }} />
          <span className="truncate">
            {tm("Based on the sample: {name}").replace("{name}", pathName(msg.sample))}
          </span>
        </div>
      )}
      <CiteContext.Provider value={citeTarget}>
        <AnswerBody text={answerBody} onChoose={msg.clarify ? onAsk : undefined} />
      </CiteContext.Provider>
      <Observations items={msg.observations} />
      {msg.citations.length > 0 && (
        <div className="mt-3">
          <div
            className={`space-y-2 ${showAllSources && msg.citations.length > 4 ? "vvs-scroll max-h-72 overflow-y-auto pr-1" : ""}`}
          >
            {visibleCitations.map((c, i) =>
              c.origin === "company-profile" || c.origin === "user-profile" ? (
                <div
                  key={i}
                  ref={sourceRef(c.rank)}
                  tabIndex={-1}
                  className={`rounded-xl border border-ink/10 bg-ink/[0.03] p-2.5 text-left outline-none transition${flashing(c.rank)}`}
                >
                  <div className="flex items-center gap-1.5 text-[11.5px]">
                    {c.origin === "user-profile" ? (
                      <UserRound className="h-3 w-3" style={{ color: ACCENT_TEXT }} />
                    ) : (
                      <Building2 className="h-3 w-3" style={{ color: ACCENT_TEXT }} />
                    )}
                    {c.rank && <SourceNumber rank={c.rank} />}
                    <span className="truncate font-medium text-ink/85">
                      {profileLabel(c.origin)}
                    </span>
                  </div>
                  {c.snippet && (
                    <div className="mt-1.5 line-clamp-2 text-[12px] leading-relaxed text-ink/65">
                      {c.snippet}
                    </div>
                  )}
                </div>
              ) : (
                <div key={i} className="flex items-stretch gap-1.5">
                  <button
                    ref={sourceRef(c.rank)}
                    onClick={() => onCitation(c, msg.citations)}
                    className={`group min-w-0 flex-1 rounded-xl border border-ink/10 bg-ink/[0.03] p-2.5 text-left transition hover:border-ink/20 hover:bg-ink/[0.06]${flashing(c.rank)}`}
                  >
                    <div className="flex items-center gap-1.5 text-[11.5px]">
                      <FileText className="h-3 w-3 text-rose-700 dark:text-rose-400" />
                      {c.rank && <SourceNumber rank={c.rank} />}
                      <span className="truncate font-medium text-ink/85">{c.label}</span>
                      {typeof c.ocrQuality === "number" && (
                        <span
                          title={tm("Recognised text (OCR) — may contain recognition errors")}
                          className={`shrink-0 rounded-full border px-1.5 py-0.5 text-[10px] ${c.ocrQuality < 70 ? "border-amber-300/40 text-amber-800/90 dark:text-amber-200/90" : "border-ink/15 text-ink/60"}`}
                        >
                          OCR {c.ocrQuality}%
                        </span>
                      )}
                      {c.sourceKind && (
                        <span
                          title={tm(
                            "Secondary source: it describes or restates other documents; the documents themselves are authoritative",
                          )}
                          className="shrink-0 rounded-full border border-ink/15 px-1.5 py-0.5 text-[10px] text-ink/60"
                        >
                          {tm("Secondary source")}
                        </span>
                      )}
                      {citationDrive(c.fileId) && (
                        <span className="ml-auto shrink-0 rounded-full border border-ink/10 bg-shade/30 px-1.5 py-0.5 text-[10px] text-ink/60">
                          {citationDrive(c.fileId)}
                        </span>
                      )}
                    </div>
                    {c.snippet && (
                      <div className="mt-1.5 line-clamp-2 text-[12px] leading-relaxed text-ink/65">
                        <HighlightedText text={c.snippet} terms={c.terms ?? []} />
                      </div>
                    )}
                  </button>
                  {onAnalyze && c.fileId.startsWith("/") && (
                    <button
                      onClick={() => onAnalyze(c.fileId)}
                      title={tm("Read and analyse this whole document (may take minutes)")}
                      className="flex w-20 shrink-0 flex-col items-center justify-center gap-1 rounded-xl border border-ink/10 bg-ink/[0.03] px-1.5 text-center text-[10.5px] leading-tight text-ink/65 transition hover:border-ink/20 hover:bg-ink/[0.06] hover:text-ink/90"
                    >
                      <FileSearch className="h-3.5 w-3.5" style={{ color: ACCENT_TEXT }} />
                      {tm("Analyse file")}
                    </button>
                  )}
                </div>
              ),
            )}
          </div>
          {msg.citations.length > 1 && (
            <button
              onClick={() => setShowAllSources((v) => !v)}
              className="mt-2 inline-flex items-center gap-1.5 rounded-lg border border-ink/10 px-2 py-1 text-[11px] text-ink/60 transition hover:border-ink/20 hover:text-ink/85"
            >
              <ChevronDown
                className={`h-3 w-3 transition-transform ${showAllSources ? "rotate-180" : ""}`}
              />
              {showAllSources
                ? tm("Show fewer passages")
                : `${tm("Show all retrieved passages")} (+${hiddenCount})`}
            </button>
          )}
        </div>
      )}
      <div className="mt-3 flex items-center gap-3">
        <span className="inline-flex items-center gap-1.5 text-[10.5px] text-ink/45">
          <ShieldCheck className="h-3 w-3" style={{ color: ACCENT_TEXT }} />
          {tm("Searched 100% locally on ViVeSecBox")}
        </span>
        <SaveToDriveButton
          text={msg.answer}
          defaultName={saveName("ai-answer", msg.answer, conversationTitle)}
          formats={
            hasMarkdownTable(msg.answer)
              ? ["pdf", "docx", "xlsx", "pptx", "md"]
              : ["pdf", "docx", "pptx", "md"]
          }
          requested={requestedFormat(msg.question) ?? undefined}
          answer
          sources={saveSources}
        />
      </div>
      <InvestigationExport meta={msg} />
      {onAsk && <NextQuestions items={msg.suggestions} onAsk={onAsk} />}
      <LiveFooter meta={msg} />
    </CardShell>
  );
}

/** A source card's number, drawn like the marks in the answer that point to it. */
function SourceNumber({ rank }: { rank: number }) {
  const { tm } = useLang();
  return (
    <span
      title={tm("Source {n}").replace("{n}", String(rank))}
      className="shrink-0 rounded-[4px] bg-ink/[0.07] px-1 py-px text-[10px] font-medium leading-none text-ink/55"
    >
      {rank}
    </span>
  );
}

/** Proactive chat: what the box noticed about the evidence of the answer. */
function Observations({ items }: { items?: string[] }) {
  const { tm } = useLang();
  if (!items?.length) return null;
  return (
    <div className="mt-3 rounded-xl border border-amber-400/30 bg-amber-400/[0.06] p-2.5">
      <div className="mb-1 flex items-center gap-1.5 text-[10.5px] uppercase tracking-wider text-ink/55">
        <Lightbulb className="h-3 w-3 text-amber-600 dark:text-amber-300" />
        {tm("Noticed")}
      </div>
      <ul className="space-y-1 text-[12px] leading-relaxed text-ink/75">
        {items.map((text, i) => (
          <li key={i} className="flex gap-1.5">
            <span className="text-ink/40">•</span>
            <span>{text}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Watchlist pilot: what is new about the entities this analyst watches. An
 *  empty conversation checks them once (the box logs it under the purpose). */
function WatchCard({ drive, onTemplate }: { drive: string; onTemplate: (text: string) => void }) {
  const { tm, lang } = useLang();
  const [items, setItems] = useState<GraphWatchCheck[] | null>(null);
  const [relations, setRelations] = useState<GraphProfile["relation_types"]>([]);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    void (async () => {
      try {
        const list = await graphApi.watchList(drive);
        if (!list.items.length) {
          if (live) setItems([]);
          return;
        }
        const [checked, profile] = await Promise.all([
          graphApi.watchCheck(drive),
          graphApi.profile(drive).catch(() => null),
        ]);
        if (!live) return;
        setRelations(profile?.profile.relation_types ?? []);
        setItems(checked.items);
      } catch {
        if (live) setFailed(true);
      }
    })();
    return () => {
      live = false;
    };
  }, [drive]);
  const code = lang.toLowerCase() as keyof GraphLabel;
  const relLabel = (type: string) => {
    const label = relations.find((r) => r.id === type)?.label;
    return label?.[code] ?? label?.en ?? type;
  };

  async function seen(id: string) {
    try {
      await graphApi.watchSeen(drive, id);
      setItems((all) => all?.map((i) => (i.id === id ? { ...i, new: [], more: [] } : i)) ?? null);
    } catch {
      toast.error(tm("The watchlist could not be changed."));
    }
  }
  async function remove(id: string) {
    try {
      await graphApi.watchRemove(drive, id);
      setItems((all) => all?.filter((i) => i.id !== id) ?? null);
    } catch {
      toast.error(tm("The watchlist could not be changed."));
    }
  }

  if (failed) {
    return (
      <div className="rounded-2xl border border-ink/10 px-4 py-2 text-[12px] text-ink/55">
        {tm("The watched entities could not be checked.")}
      </div>
    );
  }
  if (!items?.length) return null;
  const changed = items.filter((i) => i.new.length || i.more.length).length;
  return (
    <div className="rounded-2xl border border-ink/10 bg-ink/[0.03] p-4">
      <div className="mb-2 flex items-center gap-2 text-[10.5px] uppercase tracking-wider text-ink/45">
        <Eye className="h-3.5 w-3.5" style={{ color: ACCENT_TEXT }} />
        {tm("Watched")} · {items.length}
        <span className="ml-auto normal-case tracking-normal">
          {changed ? `${tm("With news")}: ${changed}` : tm("Nothing new")}
        </span>
      </div>
      <div className="space-y-2">
        {items.map((item) => (
          <div key={item.id} className="rounded-xl border border-ink/10 px-3 py-2">
            <div className="flex items-center gap-2 text-[12.5px]">
              <button
                onClick={() => onTemplate(tm("Who is directly related to: ") + item.label)}
                title={tm("Ask about it")}
                className="min-w-0 truncate text-left font-medium hover:underline"
              >
                {item.label}
              </button>
              {item.case_ref && (
                <span className="shrink-0 text-[10.5px] text-ink/45">{item.case_ref}</span>
              )}
              <span className="ml-auto flex shrink-0 items-center gap-1">
                {(item.new.length > 0 || item.more.length > 0) && (
                  <button
                    onClick={() => void seen(item.id)}
                    className="rounded-full border border-ink/15 px-2 py-0.5 text-[10.5px] text-ink/70 hover:bg-ink/[0.06]"
                  >
                    {tm("Mark as seen")}
                  </button>
                )}
                <button
                  onClick={() => void remove(item.id)}
                  title={tm("Stop watching")}
                  aria-label={tm("Stop watching")}
                  className="rounded-full p-1 text-ink/45 hover:bg-ink/[0.06] hover:text-ink"
                >
                  <X className="h-3 w-3" />
                </button>
              </span>
            </div>
            {item.missing ? (
              <div className="text-[11px] text-ink/50">{tm("Not visible in this scope now.")}</div>
            ) : !item.new.length && !item.more.length ? (
              <div className="text-[11px] text-ink/50">
                {tm("Nothing new since you last saw it.")}
              </div>
            ) : (
              <ul className="mt-1 space-y-0.5 text-[11.5px]">
                {item.new.map((c) => (
                  <li key={c.id} className="flex items-center gap-2">
                    <span
                      className="shrink-0 rounded px-1 text-[10px] font-medium"
                      style={{ backgroundColor: ACCENT, color: ON_ACCENT }}
                    >
                      {tm("new")}
                    </span>
                    <span className="shrink-0 text-ink/55">{relLabel(c.type)}</span>
                    <span className="min-w-0 truncate">{c.other.label}</span>
                    {c.start && (
                      <span className="ml-auto shrink-0 text-[10px] text-ink/45">{c.start}</span>
                    )}
                  </li>
                ))}
                {item.more.map((c) => (
                  <li key={c.id} className="flex items-center gap-2">
                    <span className="shrink-0 rounded border border-ink/15 px-1 text-[10px] text-ink/60">
                      +{c.documents - (c.before ?? 0)} {tm("documents")}
                    </span>
                    <span className="shrink-0 text-ink/55">{relLabel(c.type)}</span>
                    <span className="min-w-0 truncate">{c.other.label}</span>
                  </li>
                ))}
              </ul>
            )}
            {item.gone > 0 && (
              <div className="mt-0.5 text-[10.5px] text-ink/45">
                {tm("Earlier relations not visible now")}: {item.gone}
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

/** The general document questions a fresh chat falls back to when the box
 *  cannot name its own (E33): never an industry's. */
const FALLBACK_STARTERS: { label: string; template: string }[] = [
  { label: "Summarise a document", template: "Summarise the main points of: " },
  { label: "Deadlines and dates", template: "Which deadlines and dates appear in: " },
  { label: "Compare two documents", template: "What are the differences between: " },
  { label: "Where a topic is covered", template: "Which documents deal with: " },
];

/** Proactive chat: an empty conversation offers to continue the last one and
 *  the typical questions (the box's, from its domain profile, already in the
 *  screen language). */
function ChatStarters({
  starters,
  docQuestions,
  previous,
  onOpen,
  onTemplate,
}: {
  starters?: ChatStarter[];
  docQuestions?: DocQuestion[];
  previous?: ConversationSummary;
  onOpen: (id: string) => void;
  onTemplate: (text: string) => void;
}) {
  const { tm } = useLang();
  const items: ChatStarter[] = starters?.length
    ? starters
    : FALLBACK_STARTERS.map((s) => ({ id: s.label, label: tm(s.label), template: tm(s.template) }));
  return (
    <div className="rounded-2xl border border-ink/10 bg-ink/[0.03] p-4">
      {previous && (
        <button
          onClick={() => onOpen(previous.id)}
          className="mb-3 flex w-full items-center gap-2 rounded-xl border border-ink/10 px-3 py-2 text-left text-[12.5px] text-ink/80 transition hover:border-ink/25 hover:bg-ink/[0.06]"
        >
          <History className="h-3.5 w-3.5 shrink-0" style={{ color: ACCENT_TEXT }} />
          <span className="shrink-0 text-ink/55">{tm("Resume")}:</span>
          <span className="min-w-0 truncate font-medium">{previous.title}</span>
        </button>
      )}
      <div className="mb-2 text-[10.5px] uppercase tracking-wider text-ink/45">
        {tm("Start with a typical question")}
      </div>
      <div className="flex flex-wrap gap-1.5">
        {items.map((s) => (
          <button
            key={s.id}
            onClick={() => onTemplate(s.subject ? s.template + s.subject : s.template)}
            title={s.subject ? s.template + s.subject : s.template}
            className="inline-flex items-center gap-1.5 rounded-full border border-ink/15 px-2.5 py-1 text-[11.5px] text-ink/75 transition hover:border-ink/30 hover:bg-ink/[0.06] hover:text-ink"
          >
            <CornerDownRight className="h-3 w-3 shrink-0" style={{ color: ACCENT_TEXT }} />
            {s.label}
            {s.subject && (
              <span className="max-w-[14rem] truncate text-ink/45">
                {tm("e.g. {name}").replace("{name}", s.subject)}
              </span>
            )}
          </button>
        ))}
      </div>
      {docQuestions && docQuestions.length > 0 && (
        <>
          <div className="mb-2 mt-3 flex items-center gap-1.5 text-[10.5px] uppercase tracking-wider text-ink/45">
            <Sparkles className="h-3 w-3" style={{ color: ACCENT_TEXT }} />
            {tm("Based on your documents")}
          </div>
          <div className="flex flex-wrap gap-1.5">
            {docQuestions.map((q) => (
              <button
                key={`${q.drive}:${q.id}`}
                onClick={() => onTemplate(q.question)}
                title={tm("Generated by the AI from the documents of this room")}
                className="inline-flex max-w-full items-center gap-1.5 rounded-full border border-dashed border-ink/20 px-2.5 py-1 text-left text-[11.5px] text-ink/75 transition hover:border-ink/35 hover:bg-ink/[0.06] hover:text-ink"
              >
                <Sparkles className="h-3 w-3 shrink-0" style={{ color: ACCENT_TEXT }} />
                <span className="min-w-0">{q.question}</span>
              </button>
            ))}
          </div>
        </>
      )}
    </div>
  );
}

/** Proactive chat: the next questions the box offers; a click sends one. */
function NextQuestions({
  items,
  onAsk,
}: {
  items?: AdapterSuggestion[];
  onAsk: (text: string) => void;
}) {
  const { tm } = useLang();
  if (!items?.length) return null;
  return (
    <div className="mt-3">
      <div className="mb-1.5 text-[10.5px] uppercase tracking-wider text-ink/45">
        {tm("Suggested next questions")}
      </div>
      <div className="flex flex-wrap gap-1.5">
        {items.map((s) => (
          <button
            key={s.question}
            onClick={() => onAsk(s.question)}
            className="inline-flex max-w-full items-center gap-1.5 rounded-full border border-ink/15 px-2.5 py-1 text-left text-[11.5px] text-ink/75 transition hover:border-ink/30 hover:bg-ink/[0.06] hover:text-ink"
          >
            <CornerDownRight className="h-3 w-3 shrink-0" style={{ color: ACCENT_TEXT }} />
            <span className="min-w-0">{s.label}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

const EXPORT_FAILURE: Record<number, string> = {
  403: "The drives of this answer are no longer available to you.",
  404: "Nothing of this investigation is visible to you now.",
  409: "The starting point fits several entries; ask again with a more exact name.",
  428: "Give the case reference or the legal basis first (chat header).",
};

/** BV 1.5 / 2.5: the investigation table behind an analyst answer as a
 *  spreadsheet. The box rebuilds the table with the caller's access at this
 *  moment; the UI sends only the starting point, the levels and the drives. */
function InvestigationExport({ meta }: { meta: LiveMeta }) {
  const { tm, lang } = useLang();
  const { drive } = useDrive();
  const openGraph = useContext(GraphOpenContext);
  const openTasks = useContext(TasksOpenContext);
  const [busy, setBusy] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [started, setStarted] = useState(false);
  const list = meta.investigations ?? [];
  if (!list.length) return null;

  const rebuilt = (rows: number) =>
    `${tm("The table was rebuilt from the documents you may see now, so it differs from the answer.")} ${tm("Rows")}: ${rows}`;

  /** BV 1.3 / 2.3: the same investigation as a subgraph in the Relationships
   *  view, rebuilt on the box like the spreadsheet. */
  async function showGraph(inv: AdapterInvestigation) {
    setBusy(`${inv.start}|graph`);
    setNote(null);
    try {
      const res = await graphApi.investigationGraph(drive, {
        start: inv.start,
        levels: inv.levels,
        drives: inv.drives,
        auditId: meta.auditId,
        sharedContact: inv.sharedContact,
      });
      openGraph(res);
      if (res.rows.length !== inv.rows) setNote(rebuilt(res.rows.length));
    } catch (err) {
      const status = err instanceof AdapterGraphError ? err.status : 0;
      toast.error(tm(EXPORT_FAILURE[status] ?? "The graph could not be opened."));
    } finally {
      setBusy(null);
    }
  }

  /** BV 1.4 / 2.4: what the documents say about each person of the table, as a
   *  background task. The box rebuilds the table when the task runs; the result
   *  arrives in the background tasks as an answer with citations. */
  async function summarize(inv: AdapterInvestigation) {
    setBusy(`${inv.start}|summaries`);
    setNote(null);
    setStarted(false);
    try {
      const res = await graphApi.investigationSummaries(drive, {
        start: inv.start,
        levels: inv.levels,
        drives: inv.drives,
        auditId: meta.auditId,
        sharedContact: inv.sharedContact,
        lang: lang.toLowerCase(),
      });
      toast.success(tm("Summaries started as a background task."));
      // The toast is brief and the task list may sit behind a pane switch: keep
      // the confirmation, and a way to the list, next to the button.
      setStarted(true);
      setNote(
        res.summarised < res.people
          ? `${tm("Summaries are made for the first people of the table only.")} ${res.summarised} / ${res.people}`
          : "",
      );
    } catch (err) {
      const status = err instanceof AdapterGraphError ? err.status : 0;
      const message = tm(
        status === 429
          ? "Too many background tasks are waiting; try again later."
          : (EXPORT_FAILURE[status] ?? "The summaries could not be started."),
      );
      toast.error(message);
      setNote(message);
    } finally {
      setBusy(null);
    }
  }

  async function exportTable(inv: AdapterInvestigation, deliver: "download" | "drive") {
    setBusy(`${inv.start}|${deliver}`);
    setNote(null);
    try {
      const res = await graphApi.investigationExport(drive, {
        start: inv.start,
        levels: inv.levels,
        drives: inv.drives,
        auditId: meta.auditId,
        sharedContact: inv.sharedContact,
        lang: lang.toLowerCase(),
        deliver,
      });
      if (res.content_b64) {
        const bytes = Uint8Array.from(atob(res.content_b64), (ch) => ch.charCodeAt(0));
        const url = URL.createObjectURL(
          new Blob([bytes], { type: res.content_type || "application/octet-stream" }),
        );
        const a = document.createElement("a");
        a.href = url;
        a.download = res.name;
        a.click();
        URL.revokeObjectURL(url);
        toast.success(tm("Downloaded {name}.").replace("{name}", res.name));
      } else if (res.transferred) {
        toast.success(
          tm("Saved to {path}.").replace("{path}", savedWhere(res.path ?? "", undefined, drive)),
        );
      } else if (res.stored) {
        toast.info(
          res.reason === "permission"
            ? tm("No write permission on the drive — downloading the AIBox copy instead.")
            : res.reason === "no-drive"
              ? tm(
                  "The app was not opened from a ViVeSecBox room with a drive — downloading the AIBox copy instead.",
                )
              : res.reason === "no-channel"
                ? tm("ViVeSecBox not connected — downloading the AIBox copy instead.")
                : `${saveReasonText(res.reason || "", tm)} ${tm("The file can be downloaded here.")}`,
        );
        await downloadStoredFile(res.name, drive);
      }
      if (deliver === "drive") notifyGeneratedFilesChanged();
      if (res.rows !== inv.rows) {
        setNote(rebuilt(res.rows));
      }
    } catch (err) {
      const status = err instanceof AdapterGraphError ? err.status : 0;
      toast.error(tm(EXPORT_FAILURE[status] ?? "The spreadsheet could not be made."));
    } finally {
      setBusy(null);
    }
  }

  const button =
    "inline-flex items-center gap-1.5 rounded-full border border-ink/15 px-2.5 py-1 text-[10.5px] font-semibold text-ink/75 transition hover:border-ink/30 hover:text-ink disabled:opacity-50";
  return (
    <div className="mt-2 space-y-1.5">
      {list.map((inv) => (
        <div key={inv.start} className="flex flex-wrap items-center gap-1.5">
          <button
            disabled={!!busy}
            onClick={() => void exportTable(inv, "download")}
            className={button}
            title={tm(
              "The investigation table as a spreadsheet, rebuilt from the documents you may see now",
            )}
          >
            {busy === `${inv.start}|download` ? (
              <Loader2 className="h-3 w-3 animate-spin" />
            ) : (
              <FileSpreadsheet className="h-3 w-3" style={{ color: ACCENT_TEXT }} />
            )}
            {list.length > 1 ? `${tm("Export to Excel")} · ${inv.start}` : tm("Export to Excel")}
          </button>
          <button
            disabled={!!busy}
            onClick={() => void showGraph(inv)}
            className={button}
            title={tm(
              "The people of the investigation and their links as a graph, rebuilt from the documents you may see now",
            )}
          >
            {busy === `${inv.start}|graph` ? (
              <Loader2 className="h-3 w-3 animate-spin" />
            ) : (
              <Network className="h-3 w-3" style={{ color: ACCENT_TEXT }} />
            )}
            {tm("Open as graph")}
          </button>
          <button
            disabled={!!busy}
            onClick={() => void summarize(inv)}
            className={button}
            title={tm(
              "A short, cited summary of what the documents say about each person, made in the background from the documents you may see",
            )}
          >
            {busy === `${inv.start}|summaries` ? (
              <Loader2 className="h-3 w-3 animate-spin" />
            ) : (
              <Users className="h-3 w-3" style={{ color: ACCENT_TEXT }} />
            )}
            {tm("Summary per person")}
          </button>
          <button
            disabled={!!busy}
            onClick={() => void exportTable(inv, "drive")}
            className={button}
            title={tm("Saves the investigation table as an XLSX file on the drive")}
          >
            {busy === `${inv.start}|drive` ? (
              <Loader2 className="h-3 w-3 animate-spin" />
            ) : (
              <Save className="h-3 w-3" style={{ color: ACCENT_TEXT }} />
            )}
            {tm("Save table to drive")}
          </button>
        </div>
      ))}
      {started && (
        <div className="flex flex-wrap items-center gap-2 text-[11px] text-ink/70">
          <span>{tm("Summaries started as a background task.")}</span>
          <button
            type="button"
            onClick={openTasks}
            className="rounded-full border border-ink/15 px-2 py-0.5 font-semibold text-ink/75 hover:border-ink/30 hover:text-ink"
          >
            {tm("Show the task list")}
          </button>
        </div>
      )}
      {note && <div className="text-[11px] text-ink/60">{note}</div>}
    </div>
  );
}

function FileInlineCard({ msg }: { msg: Extract<Message, { kind: "file" }> }) {
  return (
    <div
      className="inline-flex items-center gap-3 rounded-xl border border-ink/10 px-3 py-2.5"
      style={{ backgroundColor: PANEL }}
    >
      <div className="grid h-9 w-9 place-items-center rounded-md bg-rose-400/10">
        <FileText className="h-4 w-4 text-rose-700 dark:text-rose-400" />
      </div>
      <div className="text-[13px]">
        Inserted from Drive · <span className="text-ink/55">{msg.fileId}</span>
      </div>
    </div>
  );
}

/* ---------- Presentation ---------- */

const LAYOUT_OPTIONS: { id: SlideLayout; label: string }[] = [
  { id: "bullets", label: "Bullets" },
  { id: "chart", label: "Chart" },
  { id: "big-number", label: "Big Number" },
  { id: "two-column", label: "Two-Column" },
];

function DeckCard({
  msg,
  onUpdateSlide,
  onExport,
  onCitation,
}: {
  msg: Extract<Message, { kind: "deck" }>;
  onUpdateSlide: (sid: string, patch: Partial<Slide>) => void;
  onExport?: () => void;
  onCitation: (c: Citation) => void;
}) {
  const [idx, setIdx] = useState(0);
  const [editing, setEditing] = useState(false);
  const slide = msg.slides[idx];
  const { tm } = useLang();

  function go(delta: number) {
    setEditing(false);
    setIdx((i) => Math.min(msg.slides.length - 1, Math.max(0, i + delta)));
  }

  function switchLayout(layout: SlideLayout) {
    const patch: Partial<Slide> = { layout };
    if (layout === "bullets" && !slide.bullets) {
      patch.bullets = ["Point one", "Point two", "Point three"];
    }
    if (layout === "big-number" && !slide.bigNumber) {
      patch.bigNumber = slide.bigNumber ?? "100%";
      patch.bigCaption = slide.bigCaption ?? "Headline metric to anchor the conversation.";
    }
    if (layout === "two-column" && (!slide.left || !slide.right)) {
      patch.left = slide.left ?? { title: "Current state", body: "Where we are today." };
      patch.right = slide.right ?? { title: "Target state", body: "Where Q2 takes us." };
    }
    onUpdateSlide(slide.id, patch);
  }

  return (
    <div
      className="overflow-hidden rounded-2xl border border-ink/[0.07]"
      style={{ backgroundColor: PANEL }}
    >
      {/* Header */}
      <div className="flex flex-wrap items-center gap-2 border-b border-ink/[0.07] px-4 py-2.5">
        <Presentation className="h-4 w-4" style={{ color: ACCENT_TEXT }} />
        <div className="text-[13px] font-semibold">{tm(msg.title)}</div>
        <span className="ml-1 rounded-full border border-ink/10 bg-shade/30 px-2 py-0.5 text-[10.5px] uppercase tracking-wider text-ink/55">
          Slide {idx + 1} of {msg.slides.length}
        </span>
        <div className="ml-auto flex items-center gap-1">
          <button
            onClick={() => go(-1)}
            disabled={idx === 0}
            className="grid h-7 w-7 place-items-center rounded-md border border-ink/10 bg-ink/[0.04] text-ink/70 transition hover:bg-ink/10 disabled:opacity-40"
          >
            <ChevronLeft className="h-4 w-4" />
          </button>
          <button
            onClick={() => go(1)}
            disabled={idx === msg.slides.length - 1}
            className="grid h-7 w-7 place-items-center rounded-md border border-ink/10 bg-ink/[0.04] text-ink/70 transition hover:bg-ink/10 disabled:opacity-40"
          >
            <ChevronRight className="h-4 w-4" />
          </button>
        </div>
      </div>

      {/* Slide canvas */}
      <div className="p-3 sm:p-4">
        <div
          className="relative w-full overflow-hidden rounded-xl border border-ink/10 bg-gradient-to-br from-surface-0 to-surface-1 shadow-inner"
          style={{ aspectRatio: "16 / 9" }}
        >
          <div key={slide.id} className="absolute inset-0 animate-[fadeSlide_320ms_ease-out]">
            <SlideCanvas
              slide={slide}
              editing={editing}
              onPatch={(p) => onUpdateSlide(slide.id, p)}
            />
          </div>
          {slide.source && (
            <button
              onClick={() => slide.source && onCitation(slide.source)}
              className="absolute bottom-2 right-2 inline-flex items-center gap-1 rounded-full border border-ink/10 bg-shade/50 px-2 py-1 text-[10.5px] text-ink/75 backdrop-blur hover:bg-shade/70 hover:text-ink"
              title={tm("Open source in Drive")}
            >
              <Link2 className="h-3 w-3" style={{ color: ACCENT_TEXT }} /> {tm("Source")}
            </button>
          )}
        </div>

        {/* Filmstrip */}
        <div className="mt-3 flex gap-1.5 overflow-x-auto pb-1">
          {msg.slides.map((s, i) => (
            <button
              key={s.id}
              onClick={() => {
                setEditing(false);
                setIdx(i);
              }}
              className={`group relative h-12 w-20 shrink-0 overflow-hidden rounded-md border text-[9px] transition ${
                i === idx
                  ? "border-[color:var(--vvs-accent)]"
                  : "border-ink/10 opacity-70 hover:opacity-100"
              }`}
              style={{ ["--vvs-accent" as any]: ACCENT_TEXT, backgroundColor: "var(--surface-0)" }}
            >
              <div className="absolute left-1 top-1 rounded bg-shade/40 px-1 text-ink/70">
                {i + 1}
              </div>
              <div className="flex h-full items-center justify-center px-1 text-center text-[8.5px] leading-tight text-ink/70">
                {tm(s.title)}
              </div>
            </button>
          ))}
        </div>
      </div>

      {/* Controls */}
      <div className="flex flex-wrap items-center gap-2 border-t border-ink/[0.07] px-4 py-3">
        <button
          onClick={() => setEditing((v) => !v)}
          className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[11.5px] transition ${
            editing
              ? "border-[color:var(--vvs-accent)] text-[color:var(--vvs-accent)]"
              : "border-ink/10 bg-ink/[0.04] text-ink/80 hover:bg-ink/10"
          }`}
          style={{ ["--vvs-accent" as any]: ACCENT_TEXT }}
        >
          <Pencil className="h-3.5 w-3.5" /> {editing ? tm("Done editing") : tm("Edit Content")}
        </button>

        <div className="inline-flex items-center gap-1 rounded-lg border border-ink/10 bg-shade/30 p-1">
          <LayoutTemplate className="ml-1 h-3.5 w-3.5 text-ink/50" />
          {/* Chart is offered only where the answer actually carried figures. */}
          {LAYOUT_OPTIONS.filter((l) => l.id !== "chart" || slide.chart).map((l) => (
            <button
              key={l.id}
              onClick={() => switchLayout(l.id)}
              className={`rounded-md px-2 py-1 text-[11px] transition ${
                slide.layout === l.id ? "bg-ink/[0.10] text-ink" : "text-ink/55 hover:text-ink"
              }`}
            >
              {tm(l.label)}
            </button>
          ))}
        </div>

        <div className="ml-auto">
          <SaveToDriveButton
            variant="chip"
            text={deckMarkdown(msg)}
            title={msg.title}
            defaultName={saveName("presentation")}
            formats={["pptx", "pdf", "docx", "md"]}
          />
        </div>
      </div>
      <div className="px-4 pb-3">
        <LiveFooter meta={msg} />
      </div>
    </div>
  );
}

/** Deck -> markdown; the adapter turns '## ' headings into slides, so every
 *  layout has to put its content under its own heading. */
function deckMarkdown(msg: Extract<Message, { kind: "deck" }>): string {
  return [
    `# ${msg.title}`,
    ...msg.slides.map((s, i) => {
      const lines = [`## Slide ${i + 1}: ${s.title}`];
      if (s.subtitle) lines.push(s.subtitle);
      for (const b of s.bullets ?? []) lines.push(`- ${b}`);
      if (s.chart) {
        const cells = s.chart.points.map((p) => `${p.label} = ${p.display}`);
        if (s.chart.unit) cells.push(`unit: ${s.chart.unit}`);
        lines.push(`- Chart: ${cells.join(" | ")}`);
      }
      if (s.bigNumber) lines.push(`- ${s.bigNumber}${s.bigCaption ? ` — ${s.bigCaption}` : ""}`);
      if (s.left) lines.push(`- ${s.left.title}: ${s.left.body}`);
      if (s.right) lines.push(`- ${s.right.title}: ${s.right.body}`);
      for (const m of s.milestones ?? []) lines.push(`- ${m.phase} · ${m.label}: ${m.detail}`);
      for (const c of s.cta ?? []) lines.push(`- ${c}`);
      return lines.join("\n");
    }),
  ].join("\n\n");
}

function EditableText({
  value,
  onChange,
  editing,
  className,
  multiline,
  placeholder,
}: {
  value: string;
  onChange: (v: string) => void;
  editing: boolean;
  className?: string;
  multiline?: boolean;
  placeholder?: string;
}) {
  if (!editing)
    return (
      <span className={className}>
        {value || <span className="text-ink/30">{placeholder}</span>}
      </span>
    );
  if (multiline) {
    return (
      <textarea
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className={`${className ?? ""} w-full resize-none rounded-md border border-ink/20 bg-shade/40 px-1.5 py-1 outline-none focus:border-ink/40`}
        rows={2}
      />
    );
  }
  return (
    <input
      value={value}
      onChange={(e) => onChange(e.target.value)}
      className={`${className ?? ""} w-full rounded-md border border-ink/20 bg-shade/40 px-1.5 py-1 outline-none focus:border-ink/40`}
    />
  );
}

/** Values clustered far from zero (99.79–99.87%) all render as full-height
 *  slabs on a zero axis, so there the axis starts at the data instead — and
 *  the slide says so, because a cropped axis exaggerates the differences. */
function chartScale(values: number[]) {
  const lo = Math.min(...values);
  const hi = Math.max(...values);
  const spread = hi - lo;
  if (lo > 0 && spread > 0 && spread < hi * 0.25) {
    return { floor: Math.max(0, lo - spread * 0.6), ceil: hi + spread * 0.2, zoomed: true };
  }
  return { floor: Math.min(0, lo), ceil: Math.max(0, hi), zoomed: false };
}

/** Bars for the figures the answer itself carried (adapter/llm.py "Chart:"
 *  line); the values are already number-checked against the sources. */
function BarChart({ chart }: { chart: SlideChart }) {
  const points = chart.points.slice(0, 8);
  const { floor, ceil, zoomed } = chartScale(points.map((p) => p.value));
  const span = ceil - floor || 1;
  /** Height in % of the plot area, measured up from the axis floor. */
  const pct = (v: number) => ((v - floor) / span) * 100;
  const basePct = zoomed ? 0 : pct(0);
  const peak = Math.max(...points.map((p) => Math.abs(p.value)));
  // Two or three figures would otherwise render as slabs half a slide wide.
  const inset = points.length <= 2 ? 26 : points.length === 3 ? 18 : 10;
  const axisNote = zoomed ? `axis starts at ${Number(floor.toFixed(2))}` : null;

  return (
    <>
      <div className="mt-3 flex flex-1 gap-2 pt-4 sm:gap-3">
        {points.map((p, i) => {
          const valuePct = pct(p.value);
          const bottomPct = Math.min(valuePct, basePct);
          const height = Math.max(Math.abs(valuePct - basePct), 1.5);
          const up = valuePct >= basePct;
          return (
            <div key={i} className="flex min-w-0 flex-1 flex-col">
              <div className="relative flex-1">
                <div
                  className="absolute inset-x-0 border-t border-dashed border-ink/12"
                  style={{ top: `${100 - basePct}%` }}
                />
                <div
                  className="absolute"
                  style={{
                    left: `${inset}%`,
                    right: `${inset}%`,
                    top: `${100 - bottomPct - height}%`,
                    height: `${height}%`,
                  }}
                >
                  <div
                    className="h-full w-full"
                    style={{
                      backgroundColor: ACCENT,
                      opacity: Math.abs(p.value) === peak ? 1 : 0.5,
                      borderRadius: up ? "3px 3px 0 0" : "0 0 3px 3px",
                    }}
                  />
                  <div
                    className={`absolute inset-x-0 text-center text-[9.5px] font-semibold text-ink/85 ${up ? "-top-4" : "-bottom-4"}`}
                  >
                    {p.display}
                  </div>
                </div>
              </div>
              <div className="mt-1.5 truncate text-center text-[9px] text-ink/55" title={p.label}>
                {p.label}
              </div>
            </div>
          );
        })}
      </div>
      {axisNote && <div className="mt-1 text-right text-[8.5px] text-ink/40">{axisNote}</div>}
    </>
  );
}

function SlideCanvas({
  slide,
  editing,
  onPatch,
}: {
  slide: Slide;
  editing: boolean;
  onPatch: (p: Partial<Slide>) => void;
}) {
  const { tm } = useLang();
  const base = "absolute inset-0 flex flex-col p-5 sm:p-7 text-ink";

  if (slide.layout === "title") {
    return (
      <div
        className={`${base} justify-center`}
        style={{
          background: `radial-gradient(ellipse at 20% 10%, ${ACCENT}22, transparent 60%), var(--surface-0)`,
        }}
      >
        <div className="mb-2 text-[10px] uppercase tracking-[0.18em] text-ink/45">
          ViVeSec · Board Briefing
        </div>
        <EditableText
          editing={editing}
          value={tm(slide.title)}
          onChange={(v) => onPatch({ title: v })}
          className="text-2xl font-semibold tracking-tight sm:text-3xl"
        />
        <div className="mt-2 max-w-md text-[12px] text-ink/65">
          <EditableText
            editing={editing}
            value={tm(slide.subtitle ?? "")}
            onChange={(v) => onPatch({ subtitle: v })}
          />
        </div>
        <div className="mt-6 h-1 w-16 rounded-full" style={{ backgroundColor: ACCENT }} />
      </div>
    );
  }

  if (slide.layout === "bullets") {
    return (
      <div className={base}>
        <EditableText
          editing={editing}
          value={tm(slide.title)}
          onChange={(v) => onPatch({ title: v })}
          className="text-base font-semibold tracking-tight sm:text-lg"
        />
        {(editing || slide.subtitle) && (
          <div className="mb-3 text-[11px] text-ink/55">
            <EditableText
              editing={editing}
              value={tm(slide.subtitle ?? "")}
              onChange={(v) => onPatch({ subtitle: v })}
            />
          </div>
        )}
        {!slide.subtitle && !editing && <div className="mb-3" />}
        <ul className="space-y-2">
          {(slide.bullets ?? []).map((b, i) => (
            <li
              key={i}
              className="flex items-start gap-2 text-[11px] leading-relaxed text-ink/85 sm:text-[12.5px]"
            >
              <span
                className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full"
                style={{ backgroundColor: ACCENT }}
              />
              <EditableText
                editing={editing}
                value={tm(b)}
                onChange={(v) =>
                  onPatch({ bullets: (slide.bullets ?? []).map((x, idx) => (idx === i ? v : x)) })
                }
              />
            </li>
          ))}
        </ul>
      </div>
    );
  }

  if (slide.layout === "chart" && slide.chart?.points.length) {
    return (
      <div className={base}>
        <EditableText
          editing={editing}
          value={tm(slide.title)}
          onChange={(v) => onPatch({ title: v })}
          className="text-base font-semibold tracking-tight sm:text-lg"
        />
        {slide.chart.unit && (
          <div className="mt-0.5 text-[10px] uppercase tracking-[0.16em] text-ink/45">
            {slide.chart.unit}
          </div>
        )}
        <BarChart chart={slide.chart} />
        <ul className="mt-2 space-y-1">
          {(slide.bullets ?? []).slice(0, 2).map((b, i) => (
            <li
              key={i}
              className="flex items-start gap-2 text-[10.5px] leading-snug text-ink/75 sm:text-[11.5px]"
            >
              <span
                className="mt-1.5 h-1 w-1 shrink-0 rounded-full"
                style={{ backgroundColor: ACCENT }}
              />
              <EditableText
                editing={editing}
                value={tm(b)}
                onChange={(v) =>
                  onPatch({ bullets: (slide.bullets ?? []).map((x, idx) => (idx === i ? v : x)) })
                }
              />
            </li>
          ))}
        </ul>
      </div>
    );
  }

  if (slide.layout === "big-number") {
    return (
      <div
        className={`${base} justify-center`}
        style={{
          background: `linear-gradient(135deg, ${ACCENT}18, transparent 55%), var(--surface-0)`,
        }}
      >
        <EditableText
          editing={editing}
          value={tm(slide.title)}
          onChange={(v) => onPatch({ title: v })}
          className="mb-2 text-[11px] uppercase tracking-[0.18em] text-ink/55"
        />
        <div
          className="text-5xl font-bold leading-none tracking-tight sm:text-6xl"
          style={{ color: ACCENT_TEXT }}
        >
          <EditableText
            editing={editing}
            value={slide.bigNumber ?? ""}
            onChange={(v) => onPatch({ bigNumber: v })}
          />
        </div>
        <div className="mt-3 max-w-md text-[11.5px] leading-relaxed text-ink/75 sm:text-[12.5px]">
          <EditableText
            editing={editing}
            multiline
            value={tm(slide.bigCaption ?? "")}
            onChange={(v) => onPatch({ bigCaption: v })}
          />
        </div>
      </div>
    );
  }

  if (slide.layout === "two-column") {
    return (
      <div className={base}>
        <EditableText
          editing={editing}
          value={tm(slide.title)}
          onChange={(v) => onPatch({ title: v })}
          className="mb-3 text-base font-semibold tracking-tight sm:text-lg"
        />
        <div className="grid flex-1 grid-cols-2 gap-3">
          {(["left", "right"] as const).map((side) => {
            const col = slide[side] ?? { title: "", body: "" };
            return (
              <div key={side} className="rounded-lg border border-ink/10 bg-ink/[0.03] p-3">
                <EditableText
                  editing={editing}
                  value={tm(col.title)}
                  onChange={(v) => onPatch({ [side]: { ...col, title: v } } as any)}
                  className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider"
                />
                <div className="text-[11px] leading-relaxed text-ink/75 sm:text-[12px]">
                  <EditableText
                    editing={editing}
                    multiline
                    value={tm(col.body)}
                    onChange={(v) => onPatch({ [side]: { ...col, body: v } } as any)}
                  />
                </div>
              </div>
            );
          })}
        </div>
      </div>
    );
  }

  if (slide.layout === "timeline") {
    return (
      <div className={base}>
        <EditableText
          editing={editing}
          value={tm(slide.title)}
          onChange={(v) => onPatch({ title: v })}
          className="mb-3 text-base font-semibold tracking-tight sm:text-lg"
        />
        <div className="space-y-2">
          {(slide.milestones ?? []).map((m, i) => (
            <div key={i} className="flex items-start gap-3">
              <div
                className="mt-0.5 grid h-7 w-7 shrink-0 place-items-center rounded-full text-[10px] font-bold"
                style={{ backgroundColor: `${ACCENT}22`, color: ACCENT_TEXT }}
              >
                {i + 1}
              </div>
              <div className="min-w-0 flex-1">
                <div className="text-[12px] font-semibold text-ink">
                  {tm(m.phase)} <span className="text-ink/55">· {tm(m.label)}</span>
                </div>
                <div className="text-[11px] leading-relaxed text-ink/70">{tm(m.detail)}</div>
              </div>
            </div>
          ))}
        </div>
      </div>
    );
  }

  // cta
  return (
    <div
      className={base}
      style={{ background: `linear-gradient(180deg, transparent, ${ACCENT}10), var(--surface-0)` }}
    >
      <EditableText
        editing={editing}
        value={tm(slide.title)}
        onChange={(v) => onPatch({ title: v })}
        className="mb-3 text-base font-semibold tracking-tight sm:text-lg"
      />
      <ol className="space-y-2">
        {(slide.cta ?? []).map((c, i) => (
          <li
            key={i}
            className="flex items-start gap-2 text-[11.5px] leading-relaxed text-ink/85 sm:text-[12.5px]"
          >
            <span
              className="mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-md text-[10px] font-bold"
              style={{ backgroundColor: ACCENT, color: ON_ACCENT }}
            >
              {i + 1}
            </span>
            <EditableText
              editing={editing}
              value={tm(c)}
              onChange={(v) =>
                onPatch({ cta: (slide.cta ?? []).map((x, idx) => (idx === i ? v : x)) })
              }
            />
          </li>
        ))}
      </ol>
      <div className="mt-auto pt-3 text-[10px] uppercase tracking-[0.18em] text-ink/45">
        Prepared by ViVeSec AI · Confidential
      </div>
    </div>
  );
}

/* ---------- Drive ---------- */

/** Generated documents that are still on the AI Box: either the ViVeSecBox was
 *  not connected or it refused the write, so the drive never got them. */
function GeneratedFilesSection({ drive }: { drive: string }) {
  const { tm } = useLang();
  const [files, setFiles] = useState<GeneratedFile[]>([]);

  const load = useCallback(async () => {
    const res = await listGeneratedFiles({ data: { drive: drive || undefined } });
    setFiles(res.ok ? res.files : []);
  }, [drive]);

  useEffect(() => {
    void load();
    const listener = () => void load();
    generatedFilesListeners.add(listener);
    return () => {
      generatedFilesListeners.delete(listener);
    };
  }, [load]);

  if (!files.length) return null;

  return (
    <div className="mb-2 rounded-xl border border-amber-300/20 bg-amber-300/[0.04] p-2">
      <div className="mb-1 flex items-center gap-1.5 px-1 text-[10px] uppercase tracking-wider text-amber-800/70 dark:text-amber-200/70">
        <AlertTriangle className="h-3 w-3" />
        {tm("Generated, kept on the AI Box")}
      </div>
      {files.map((f) => (
        <button
          key={f.name}
          onClick={() => void downloadStoredFile(f.name, drive)}
          className="flex w-full items-center gap-2 rounded-lg px-1.5 py-1.5 text-left transition hover:bg-ink/[0.05]"
          title={tm("Download to this device")}
        >
          <FileText className="h-3.5 w-3.5 shrink-0 text-ink/60" />
          <span className="truncate text-[12.5px]">{f.name}</span>
          <span className="ml-auto shrink-0 text-[11px] text-ink/40">{formatBytes(f.size)}</span>
        </button>
      ))}
    </div>
  );
}

function formatBytes(n: number) {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

function DrivePanel(props: {
  open: boolean;
  onClose: () => void;
  files: DriveFile[];
  search: string;
  setSearch: (s: string) => void;
  view: "grid" | "list";
  setView: (v: "grid" | "list") => void;
  highlightedId: string | null;
  onSelectFile: (f: DriveFile) => void;
  onInsertFile: (f: DriveFile) => void;
  onAnalyze: (f: DriveFile) => void;
  pickerOpen: boolean;
  onPickerOpen: () => void;
  onOpenExplorer: () => void;
  getFile: (id: string) => DriveFile | undefined;
  onSnippetSelect?: (c: Citation) => void;
  searchSnippets?: Citation[];
  drives: DriveInfo[];
  drive: string;
  driveName: string;
  drivePicker: boolean;
  onSelectDrive: (path: string) => void;
  folders: BrowseFolder[];
  cwd: string;
  /** R-K5 3/3: the drive of the folder on screen ("" at the common root of
   *  several browsed drives), its name, whether several drives are browsed,
   *  and the name of their common root. */
  browseRoot: string;
  browseName: string;
  browseMulti: boolean;
  browseLabel: string;
  onOpenFolder: (path: string) => void;
  searching: boolean;
  searchTruncated: boolean;
  loading: boolean;
  error: string;
  onRefresh: () => void;
  scopeDrives: ScopeDrive[];
  selectedDrives: string[];
  onToggleScopeDrive: (path: string) => void;
  onClearScope: () => void;
  /** The drives came from the box probe (DRIVE_PROBE_HINT). */
  scopeProbed?: boolean;
  /** AC9: name prefixes the search leaves out (from /ui/scope). */
  excludeMarkers?: string[];
}) {
  const {
    open,
    onClose,
    files,
    search,
    setSearch,
    view,
    setView,
    highlightedId,
    onSelectFile,
    onInsertFile,
    onAnalyze,
    onSnippetSelect,
    searchSnippets = [],
  } = props;
  const { folders, cwd, onOpenFolder, searching, searchTruncated, drive } = props;
  const { browseRoot, browseName, browseMulti, browseLabel } = props;
  const excludeMarkers = props.excludeMarkers ?? [];
  const excluded = (path: string) => isExcludedPath(path, excludeMarkers, props.scopeDrives);

  // Breadcrumb from the browsed drive's root down to the folder on screen;
  // with several drives the common root comes first.
  const crumbs =
    browseRoot && cwd.startsWith(browseRoot)
      ? cwd.slice(browseRoot.length).split("/").filter(Boolean)
      : [];
  const parent: string | null = crumbs.length
    ? cwd.slice(0, cwd.lastIndexOf("/"))
    : browseMulti && browseRoot
      ? ""
      : null;
  const activeRoot = drive.replace(/\/+$/, "");
  const { drives, driveName, drivePicker, onSelectDrive, loading, error, onRefresh } = props;
  const { t, tm } = useLang();
  const [actionFor, setActionFor] = useState<string | null>(null);
  const [autoOpen, setAutoOpen] = useState(false);
  const [driveMenu, setDriveMenu] = useState(false);

  return (
    <>
      {/* Mobile backdrop */}
      <div
        onClick={onClose}
        className={`fixed inset-0 z-40 bg-black/50 backdrop-blur-sm transition-opacity lg:hidden ${open ? "opacity-100" : "pointer-events-none opacity-0"}`}
      />
      <aside
        data-tour="drive"
        className={`fixed inset-y-0 right-0 z-50 flex min-h-0 w-[88vw] max-w-[400px] flex-col border-l border-ink/5 transition-transform duration-500 ease-out lg:static lg:order-1 lg:max-w-none lg:translate-x-0 lg:border-l-0 ${
          open ? "translate-x-0" : "translate-x-full lg:hidden"
        } ${open ? "lg:flex lg:min-w-0 lg:flex-1 lg:basis-0" : ""}`}
        style={{ backgroundColor: "var(--surface-1)" }}
      >
        {/* Header — matches screenshot */}
        <div className="shrink-0 border-b border-ink/5">
          <div
            className="flex items-center gap-3 px-4 py-3 lg:hidden"
            style={{ backgroundColor: "var(--surface-0)" }}
          >
            <button
              onClick={onClose}
              className="grid h-9 w-9 place-items-center rounded-full bg-ink/5"
            >
              <ArrowLeft className="h-4 w-4" />
            </button>
            <div className="text-sm font-semibold">{t.headerTitle}</div>
          </div>

          <div className="flex items-center justify-between px-3 py-2">
            {/* Demo/test only: the production build gets its drive from the box
                session, so the picker is not advertised there. */}
            {drivePicker ? (
              <div className="relative ml-2 min-w-0">
                <button
                  onClick={() => setDriveMenu((v) => !v)}
                  className="inline-flex max-w-full items-center gap-1.5 rounded-md border border-ink/10 bg-ink/[0.04] px-2 py-1 text-[12px] text-ink/85 hover:bg-ink/10"
                  title={tm("Demo only: switch drive")}
                >
                  <Laptop className="h-3.5 w-3.5 shrink-0" style={{ color: ACCENT_TEXT }} />
                  <span className="truncate">{driveName || t.driveRoot}</span>
                  <ChevronDown className="h-3 w-3 shrink-0 text-ink/50" />
                </button>
                {driveMenu && (
                  <div
                    className="absolute left-0 top-full z-50 mt-1 w-56 overflow-hidden rounded-lg border border-ink/10 shadow-xl"
                    style={{ backgroundColor: "var(--surface-3)" }}
                  >
                    <div className="border-b border-ink/5 px-3 py-1.5 text-[10px] uppercase tracking-wider text-ink/40">
                      {tm("Demo only: switch drive")}
                    </div>
                    {props.drives.map((d) => (
                      <button
                        key={d.path}
                        onClick={() => {
                          setDriveMenu(false);
                          onSelectDrive(d.path);
                        }}
                        className={`flex w-full items-center gap-2 px-3 py-2 text-left text-[13px] transition hover:bg-ink/10 ${d.path === props.drive ? "text-ink" : "text-ink/70"}`}
                      >
                        <Laptop
                          className="h-3.5 w-3.5"
                          style={{
                            color: d.path === props.drive ? ACCENT_TEXT : inkText(0.4),
                          }}
                        />
                        <span className="flex-1 truncate">{d.name}</span>
                        {d.path === props.drive && (
                          <Check className="h-3.5 w-3.5" style={{ color: ACCENT_TEXT }} />
                        )}
                      </button>
                    ))}
                    {!props.drives.length && (
                      <div className="px-3 py-2 text-[12px] text-ink/50">
                        {tm("No drives found on the box.")}
                      </div>
                    )}
                  </div>
                )}
              </div>
            ) : props.scopeDrives.length > 1 ? (
              // Several drives in reach (R-K5): say which one is listed here.
              <div
                className="ml-2 inline-flex min-w-0 items-center gap-1.5 text-[12px] text-ink/80"
                title={browseRoot || undefined}
              >
                <Laptop className="h-3.5 w-3.5 shrink-0" style={{ color: ACCENT_TEXT }} />
                <span className="truncate">{browseRoot ? browseName : browseLabel}</span>
              </div>
            ) : (
              <>
                <div className="ml-2 hidden sm:block text-[12px] uppercase tracking-wider text-ink/45">
                  {t.driveRootFull}
                </div>
                <div className="ml-2 sm:hidden text-[11px] uppercase tracking-wider text-ink/45">
                  {t.driveRoot}
                </div>
              </>
            )}
            <div className="ml-auto flex items-center gap-1">
              <button
                onClick={props.onOpenExplorer}
                className="grid h-8 w-8 place-items-center rounded-md hover:bg-ink/10"
                title={tm("Open File Explorer")}
                aria-label={tm("Open File Explorer")}
              >
                <Home className="h-4 w-4" style={{ color: ACCENT_TEXT }} />
              </button>
              <button
                onClick={() => {
                  onRefresh();
                  notifyGeneratedFilesChanged();
                }}
                disabled={loading}
                className="grid h-8 w-8 place-items-center rounded-md hover:bg-ink/10 disabled:opacity-40"
                title={t.refresh}
              >
                <RefreshCw className={`h-4 w-4 text-ink/70 ${loading ? "animate-spin" : ""}`} />
              </button>
              <button
                onClick={() => setView(view === "list" ? "grid" : "list")}
                className="grid h-8 w-8 place-items-center rounded-md hover:bg-ink/10"
                title={t.toggleView}
              >
                <List className="h-4 w-4 text-ink/70" />
              </button>
              <button
                onClick={onClose}
                className="ml-1 hidden lg:grid h-8 w-8 place-items-center rounded-md hover:bg-ink/10"
              >
                <X className="h-4 w-4 text-ink/70" />
              </button>
            </div>
          </div>

          <div className="flex items-center gap-2 px-3 pb-3">
            <div className="relative flex-1">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink/40" />
              <input
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value);
                  setAutoOpen(true);
                }}
                onFocus={() => setAutoOpen(true)}
                onBlur={() => setTimeout(() => setAutoOpen(false), 180)}
                placeholder={browseMulti ? tm("Search the selected drives") : tm("Search this drive")}
                className="w-full rounded-md border border-ink/10 bg-surface-3 py-2 pl-7 pr-2 text-[12.5px] text-ink placeholder:text-ink/40 outline-none focus:border-ink/20"
              />
              {autoOpen &&
                search.trim().length >= 2 &&
                (files.length > 0 || searchSnippets.length > 0) && (
                  <div className="vvs-scroll absolute left-0 right-0 top-full z-30 mt-1 max-h-72 overflow-y-auto rounded-md border border-ink/10 bg-surface-2 shadow-2xl shadow-shade/60">
                    {files.length > 0 && (
                      <>
                        <div className="px-2.5 pt-2 pb-1 text-[10px] uppercase tracking-wider text-ink/40">
                          {tm("Files")}
                        </div>
                        {files.slice(0, 4).map((f) => {
                          const Icon = fileIcon(f.type);
                          return (
                            <button
                              key={f.id}
                              onMouseDown={() => {
                                onSelectFile(f);
                                setAutoOpen(false);
                              }}
                              className="flex w-full items-center gap-2 px-2.5 py-1.5 text-left text-[12.5px] hover:bg-ink/5"
                            >
                              <Icon className="h-3.5 w-3.5 text-ink/60" />
                              <span className="min-w-0 flex-1 truncate">{f.name}</span>
                              <DriveTag path={f.id} />
                            </button>
                          );
                        })}
                      </>
                    )}
                    {searchSnippets.length > 0 && (
                      <>
                        <div className="border-t border-ink/5 px-2.5 pt-2 pb-1 text-[10px] uppercase tracking-wider text-ink/40">
                          {tm("In-document matches")}
                        </div>
                        {searchSnippets.map((c, i) => (
                          <button
                            key={i}
                            onMouseDown={() => {
                              onSnippetSelect?.(c);
                              setAutoOpen(false);
                            }}
                            className="flex w-full flex-col gap-0.5 px-2.5 py-2 text-left hover:bg-ink/5"
                          >
                            <div className="flex items-center gap-1.5 text-[11px] text-ink/55">
                              <FileText className="h-3 w-3 text-rose-700 dark:text-rose-400" />{" "}
                              {c.label}
                              <span className="ml-auto rounded-full border border-ink/10 bg-shade/30 px-1.5 text-[10px] text-ink/70">
                                {c.score}%
                              </span>
                            </div>
                            <div className="line-clamp-2 text-[11.5px] text-ink/80">
                              <HighlightedText text={c.snippet ?? ""} terms={c.terms ?? []} />
                            </div>
                          </button>
                        ))}
                      </>
                    )}
                  </div>
                )}
            </div>
          </div>
          <div className="flex items-center justify-center gap-1.5 px-3 pb-2 text-[10px] text-ink/45">
            <ShieldCheck className="h-3 w-3" style={{ color: ACCENT_TEXT }} />
            {tm("Searched 100% locally on ViVeSecBox")}
          </div>

          {/* Search scope. Only shown when the box granted more than one
              drive, so the single-drive deployment looks exactly as before. */}
          {props.scopeDrives.length > 1 && (
            <div className="border-t border-ink/5 px-3 py-2">
              <div className="mb-1.5 text-[10px] uppercase tracking-wider text-ink/40">
                {tm("Search in")}
              </div>
              <div className="flex flex-wrap gap-1.5">
                <button
                  onClick={props.onClearScope}
                  className={`rounded-full border px-2 py-1 text-[11px] transition ${
                    props.selectedDrives.length === 0
                      ? "border-transparent text-white"
                      : "border-ink/10 text-ink/70 hover:bg-ink/10"
                  }`}
                  style={
                    props.selectedDrives.length === 0 ? { backgroundColor: ACCENT } : undefined
                  }
                >
                  {tm("All drives")}
                </button>
                {props.scopeDrives.map((d) => {
                  const on = props.selectedDrives.includes(d.path);
                  return (
                    <button
                      key={d.path}
                      onClick={() => props.onToggleScopeDrive(d.path)}
                      title={d.path}
                      className={`inline-flex items-center gap-1 rounded-full border px-2 py-1 text-[11px] transition ${
                        on
                          ? "border-transparent text-white"
                          : "border-ink/10 text-ink/70 hover:bg-ink/10"
                      }`}
                      style={on ? { backgroundColor: ACCENT } : undefined}
                    >
                      {d.active && (
                        <CircleDot
                          className="h-2.5 w-2.5"
                          style={{ color: on ? ON_ACCENT : ACCENT_TEXT }}
                        />
                      )}
                      {d.name}
                    </button>
                  );
                })}
              </div>
            </div>
          )}
          {props.scopeProbed && (
            <div className="border-t border-ink/5 px-3 py-1.5 text-[10.5px] leading-snug text-ink/50">
              {tm(DRIVE_PROBE_HINT)}
            </div>
          )}
          {excludeMarkers.length > 0 && (
            <div className="flex flex-wrap items-center gap-1 border-t border-ink/5 px-3 py-1.5 text-[10.5px] leading-snug text-ink/50">
              <span>{tm("Left out of search: folders and files whose name starts with")}</span>
              {excludeMarkers.map((m) => (
                <code key={m} className="rounded bg-ink/5 px-1 text-ink/70">
                  {m}
                </code>
              ))}
            </div>
          )}
        </div>

        {/* Breadcrumb — hidden while searching, which spans the selected drives */}
        {!searching && (
          <div className="flex items-center gap-1 border-b border-ink/5 px-3 py-1.5 text-[11.5px] text-ink/55">
            {browseMulti && (
              <button
                onClick={() => onOpenFolder("")}
                className={`shrink-0 rounded px-1.5 py-0.5 transition hover:bg-ink/10 ${browseRoot ? "text-ink/70" : "text-ink"}`}
              >
                {browseLabel}
              </button>
            )}
            {browseRoot && (
              <span className="flex min-w-0 items-center gap-1">
                {browseMulti && <ChevronRight className="h-3 w-3 shrink-0 text-ink/30" />}
                <button
                  onClick={() => onOpenFolder(browseRoot)}
                  className={`truncate rounded px-1.5 py-0.5 transition hover:bg-ink/10 ${crumbs.length ? "text-ink/70" : "text-ink"}`}
                >
                  {browseName || t.driveRoot}
                </button>
              </span>
            )}
            {crumbs.map((seg, i) => (
              <span key={seg + i} className="flex min-w-0 items-center gap-1">
                <ChevronRight className="h-3 w-3 shrink-0 text-ink/30" />
                <button
                  onClick={() => onOpenFolder(`${browseRoot}/${crumbs.slice(0, i + 1).join("/")}`)}
                  className={`truncate rounded px-1.5 py-0.5 transition hover:bg-ink/10 ${i === crumbs.length - 1 ? "text-ink" : "text-ink/70"}`}
                >
                  {seg}
                </button>
              </span>
            ))}
          </div>
        )}

        {searching && (
          <div className="border-b border-ink/5 px-3 py-1.5 text-[11.5px] text-ink/55">
            {browseMulti
              ? files.length === 1
                ? tm("1 matching file in the selected drives")
                : `${files.length} ${tm("matching files in the selected drives")}`
              : files.length === 1
                ? tm("1 matching file in this drive")
                : `${files.length} ${tm("matching files in this drive")}`}
            {searchTruncated && (
              <span className="ml-1 text-amber-700/80 dark:text-amber-300/80">
                ({tm("first results only")})
              </span>
            )}
          </div>
        )}

        {/* File list */}
        <div className="vvs-scroll min-h-0 flex-1 overflow-y-auto p-2">
          {/* This session's generated files belong to the active drive. */}
          {!searching && (!browseRoot || browseRoot === activeRoot) && (
            <GeneratedFilesSection drive={drive} />
          )}

          {!searching && parent !== null && !loading && (
            <button
              onClick={() => onOpenFolder(parent)}
              className="mb-1 flex w-full items-center gap-3 rounded-xl px-2.5 py-2 text-left transition hover:bg-ink/[0.04]"
            >
              <div className="grid h-9 w-9 shrink-0 place-items-center rounded-md bg-ink/5">
                <CornerLeftUp className="h-4 w-4 text-ink/60" />
              </div>
              <div className="text-[13px] text-ink/70">..</div>
            </button>
          )}

          {!searching &&
            folders.map((d) => (
              <button
                key={d.path}
                onClick={() => onOpenFolder(d.path)}
                title={d.drive ? d.path : undefined}
                className="mb-1 flex w-full items-center gap-3 rounded-xl px-2.5 py-2 text-left transition hover:bg-ink/[0.04]"
              >
                <div className="grid h-9 w-9 shrink-0 place-items-center rounded-md bg-sky-400/10">
                  {d.drive ? (
                    <Laptop className="h-4 w-4 text-sky-700 dark:text-sky-300" />
                  ) : (
                    <Folder className="h-4 w-4 text-sky-700 dark:text-sky-300" />
                  )}
                </div>
                <div className="min-w-0 flex-1 truncate text-[13px] font-medium">{d.name}</div>
                {!d.drive && excluded(d.path) && <ExcludedTag />}
                {d.active && (
                  <span
                    className="inline-flex shrink-0 items-center gap-1 text-[10.5px] text-ink/55"
                    title={tm("Active drive: files are saved here and searched by default")}
                  >
                    <CircleDot className="h-2.5 w-2.5" style={{ color: ACCENT_TEXT }} />
                    {tm("Active drive")}
                  </span>
                )}
                <ChevronRight className="h-4 w-4 shrink-0 text-ink/30" />
              </button>
            ))}

          {loading && files.length === 0 && (
            <div className="grid h-full place-items-center text-center text-xs text-ink/40">
              <div>
                <RefreshCw className="mx-auto mb-2 h-6 w-6 animate-spin" />
                {tm("Loading files from the box…")}
              </div>
            </div>
          )}

          {!loading && error && (
            <div className="grid h-full place-items-center px-4 text-center text-xs text-rose-800/80 dark:text-rose-200/80">
              <div>
                <AlertTriangle className="mx-auto mb-2 h-6 w-6" />
                {tm(isChannelDown(error) ? CHANNEL_LOST_TEXT : "Could not read the drive from the box.")}
                {!isChannelDown(error) && <div className="mt-1 text-[11px] text-ink/40">{error}</div>}
                <button
                  onClick={onRefresh}
                  className="mt-3 rounded-lg border border-ink/15 px-2.5 py-1 text-[11px] font-semibold text-ink/80 hover:bg-ink/10"
                >
                  {tm("Retry")}
                </button>
              </div>
            </div>
          )}

          {!loading && !error && files.length === 0 && folders.length === 0 && (
            <div className="grid h-full place-items-center text-center text-xs text-ink/40">
              <div>
                <Database className="mx-auto mb-2 h-6 w-6" />
                {searching ? tm("No files match your search.") : tm("This folder is empty.")}
              </div>
            </div>
          )}

          {view === "list" ? (
            <ul className="space-y-1">
              {files.map((f) => {
                const Icon = fileIcon(f.type);
                const hi = highlightedId === f.id;
                return (
                  <li key={f.id}>
                    <div
                      className={`group rounded-xl border transition ${hi ? "border-[color:var(--vvs-accent)] bg-[color:var(--vvs-accent)]/10" : "border-transparent hover:bg-ink/[0.04]"}`}
                      style={{ ["--vvs-accent" as any]: ACCENT_TEXT }}
                    >
                      <div className="flex w-full items-center gap-3 px-2.5 py-2.5">
                        <button
                          onClick={() => onSelectFile(f)}
                          className="flex min-w-0 flex-1 items-center gap-3 text-left"
                        >
                          <div
                            className={`grid h-9 w-9 shrink-0 place-items-center rounded-md ${fileTint(f.type)}`}
                          >
                            <Icon className="h-4 w-4" />
                          </div>
                          <div className="min-w-0 flex-1">
                            <div className="flex min-w-0 items-center gap-1.5">
                              <span className="truncate text-[13px] font-medium">{f.name}</span>
                              {searching && <DriveTag path={f.id} />}
                              {excluded(f.id) && <ExcludedTag />}
                            </div>
                            <div className="truncate text-[11px] text-ink/45">
                              {f.folder ? `${f.folder} · ` : ""}
                              {f.size} · {f.modified}
                            </div>
                          </div>
                        </button>
                        <button
                          onClick={() => setActionFor(actionFor === f.id ? null : f.id)}
                          aria-label={tm("File actions")}
                          className="grid h-9 w-9 shrink-0 place-items-center rounded-md transition hover:bg-ink/10 lg:h-7 lg:w-7 lg:opacity-0 lg:group-hover:opacity-100"
                        >
                          <MoreVertical className="h-4 w-4 text-ink/60 lg:h-3.5 lg:w-3.5" />
                        </button>
                      </div>
                      {actionFor === f.id && (
                        <div className="border-t border-ink/5 px-2.5 py-2">
                          <div className="flex flex-wrap gap-2">
                            <button
                              onClick={() => {
                                onAnalyze(f);
                                setActionFor(null);
                              }}
                              className="inline-flex flex-1 sm:flex-none items-center justify-center gap-1.5 rounded-md px-3 py-2 text-[12px] font-medium"
                              style={{ backgroundColor: ACCENT, color: ON_ACCENT }}
                            >
                              <Zap className="h-3.5 w-3.5" /> {tm("Analyze with AI")}
                            </button>
                            <button
                              onClick={() => {
                                onInsertFile(f);
                                setActionFor(null);
                              }}
                              className="inline-flex flex-1 sm:flex-none items-center justify-center gap-1.5 rounded-md border border-ink/10 bg-ink/[0.04] px-3 py-2 text-[12px] hover:bg-ink/10"
                            >
                              <Send className="h-3.5 w-3.5" /> {tm("Insert into chat")}
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          ) : (
            <div className="grid grid-cols-2 gap-2 p-1">
              {files.map((f) => {
                const Icon = fileIcon(f.type);
                const hi = highlightedId === f.id;
                return (
                  <button
                    key={f.id}
                    onClick={() => onSelectFile(f)}
                    className={`rounded-xl border p-3 text-left transition ${hi ? "border-[color:var(--vvs-accent)] bg-[color:var(--vvs-accent)]/10" : "border-ink/10 bg-ink/[0.03] hover:bg-ink/[0.06]"}`}
                    style={{ ["--vvs-accent" as any]: ACCENT_TEXT }}
                  >
                    <div
                      className={`mb-2 grid h-9 w-9 place-items-center rounded-md ${fileTint(f.type)}`}
                    >
                      <Icon className="h-4 w-4" />
                    </div>
                    <div className="truncate text-[12.5px] font-medium">{f.name}</div>
                    <div className="mt-0.5 text-[10.5px] text-ink/45">{f.size}</div>
                    {searching && <DriveTag path={f.id} className="mt-1 inline-block" />}
                    {excluded(f.id) && <ExcludedTag className="mt-1" />}
                  </button>
                );
              })}
            </div>
          )}
        </div>
      </aside>
    </>
  );
}
