// Client for the ViVeSec AIBox adapter's agentic UI channel
// (spec §2.4: POST /api/v1/ui/ask + POST /api/v1/ui/poll bounded long-poll).
//
// This is the PRODUCTION path: the UI talks to the same adapter the ViVeSecBox
// uses (the adapter fronts the RAG service + generation and enforces the
// VVS-Drive hard filter).
//
// Every request targets the versioned /api/v1/... contract — never a framework
// internal route — so any UI version works against any AIBox version, which is
// what the ViVeSecBox embedding requires.
//
// Env (server side only):
//   ADAPTER_URL         adapter base url (default http://127.0.0.1:80)
//   ADAPTER_DEMO_DRIVE  default VVS-Drive path (default /storage/drives/finance/)
//   ADAPTER_DEMO_USER   default VVS-User id (default demo)

import { appTunnelPrefix } from "../app-switch";
import { followAuthSignal, withCsrf } from "../auth/client";
import { AUTH_SIGNAL_HEADER } from "../auth/protocol";
import { readBoxVersion, type BoxVersion } from "../build-info";
import { channelFetch, isChannelDown } from "./frame-channel";
import { errorFromBody, frameRejection, withErrorsInBody } from "./frame-rejection";
import { readBoxShutdown, type BoxShutdown } from "./box-shutdown";

export type ChatProfile = "grounded" | "hybrid";
export type ChatPolicy = {
  policy: "locked_grounded" | "locked_hybrid" | "selectable_grounded" | "selectable_hybrid";
  default_profile: ChatProfile;
  allow_switch: boolean;
};

export type AdapterCitation = {
  ref: number;
  path: string | null;
  page_number: number | null;
  chunk_id: string | null;
  score: number | null;
  snippet: string;
  /** E10b: mean OCR confidence (0-100) when the passage is recognised text. */
  ocr_quality?: number;
  /** 40/7, 46/1: a presentation, summary, guide or description passage (secondary source). */
  source_kind?: string;
  /** E32 S7: "company-profile" is the approved company fields, not a file. */
  origin?: string;
  title?: string | null;
};

export type AdapterHit = {
  rank: number;
  path: string | null;
  chunk_id: string | null;
  page_number: number | null;
  score: number | null;
  snippet: string;
};

export type AdapterConfidence = {
  score: number;
  band: "green" | "amber" | "red";
  /** C6 audit id — also the join key for /ui/feedback ratings. */
  audit_id?: string;
  components?: Record<string, { points: number; max: number }>;
};

export type AdapterAnswer = {
  ok: boolean;
  profile?: ChatProfile;
  audit_id?: string;
  drive?: string;
  user?: string;
  corpus_id?: string;
  answer: string;
  backend?: string;
  action?: string | null;
  confidence?: AdapterConfidence;
  files?: { path: string; mtime: number | null; size: number | null }[];
  citations: AdapterCitation[];
  hits: AdapterHit[];
  error?: string;
  /** The analyst planner asks back (a "- option" list may follow the question). */
  clarify?: boolean;
  /** Analyst investigation tables of the answer (graph.investigations), without
   *  their rows: the export rebuilds the table on the box. */
  investigations?: AdapterInvestigation[];
  /** Proactive chat: next questions offered under an analyst answer. */
  suggestions?: AdapterSuggestion[];
  /** Proactive chat: what the box noticed about the evidence (sentences). */
  observations?: string[];
  /** E30 A8b: the message was taken as a task; the stored proposal. */
  officeProposal?: OfficeProposal;
  /** E30 A8b: the message may be a task; the client may offer to run it. */
  officeOffer?: OfficeOffer;
  /** E32 S6: the Office chat wrote the answer on this sample (a drive path). */
  sample?: string;
};

/** E30 A8b, R-M3: the offer under a chat answer; a task's comes with its proposal. */
export type OfficeOffer = {
  kind: string;
  by?: string;
  text?: string;
  proposal?: OfficeProposal;
};

function readOffer(raw: unknown): OfficeOffer | undefined {
  if (!raw || typeof raw !== "object") return undefined;
  const v = raw as Record<string, unknown>;
  return {
    kind: str(v.kind),
    by: str(v.by) || undefined,
    text: str(v.text) || undefined,
    proposal: readProposal(v.proposal) ?? undefined,
  };
}

export type AdapterSuggestion = { label: string; question: string };

function suggestionsOf(raw: unknown): AdapterSuggestion[] | undefined {
  if (!Array.isArray(raw)) return undefined;
  const out = raw.flatMap((item) => {
    const s = item as Record<string, unknown>;
    if (typeof s?.question !== "string" || !s.question) return [];
    const label = typeof s.label === "string" && s.label ? s.label : s.question;
    return [{ label, question: s.question }];
  });
  return out.length ? out : undefined;
}

function observationsOf(raw: unknown): string[] | undefined {
  if (!Array.isArray(raw)) return undefined;
  const out = raw.filter((x): x is string => typeof x === "string" && x.trim() !== "");
  return out.length ? out : undefined;
}

export type AdapterInvestigation = {
  start: string;
  levels: number;
  rows: number;
  truncated: boolean;
  /** The scope of the table; the export narrows to the same drives. */
  drives?: string[];
  /** It took the "through a shared contact" step: the rebuild must take it too. */
  sharedContact?: boolean;
};

function investigationsOf(graph: unknown): AdapterInvestigation[] | undefined {
  const list = (graph as { investigations?: unknown } | null)?.investigations;
  if (!Array.isArray(list)) return undefined;
  const out = list.flatMap((raw) => {
    const inv = raw as Record<string, unknown>;
    if (typeof inv.start !== "string" || !inv.start) return [];
    return [
      {
        start: inv.start,
        levels: typeof inv.levels === "number" ? inv.levels : 2,
        rows: Array.isArray(inv.rows) ? inv.rows.length : 0,
        truncated: inv.truncated === true,
        drives: Array.isArray(inv.drives)
          ? inv.drives.filter((d): d is string => typeof d === "string")
          : undefined,
        sharedContact: inv.shared_contact === true ? true : undefined,
      },
    ];
  });
  return out.length ? out : undefined;
}

/** On-box speech capabilities (adapter/voice.py). Both default to off. */
export type AdapterVoice = { stt: boolean; tts: boolean };

/** Concept 5.2: whether queries must name a case reference or legal basis. */
export type PurposeField = "case_ref" | "legal_basis";
export type AdapterPurposeConfig = {
  mode: "off" | "optional" | "required";
  /** The fields the box asks for (ADAPTER_PURPOSE_FIELDS). */
  fields: PurposeField[];
  /** "any": one of the fields is enough when required; "all": every one. */
  require: "any" | "all";
  legalBases: string[];
  caseRefPattern: string | null;
  /** A case reference of the expected form, shown as the example. */
  caseRefExample?: string | null;
  /** The box numbers cases (casenum.py): it offers the next number and checks a
   *  typed one against the template, so the client does not check the form. */
  caseNumbering: boolean;
};

/** What this box offers (ADAPTER_APP_MODE): analyst = chat + relationships only. */
export type AdapterApp = {
  mode: "workspace" | "analyst";
  driveBrowser: boolean;
  quickActions: boolean;
  orchestrator: boolean;
  purpose: AdapterPurposeConfig;
  /** The watchlist pilot (ADAPTER_WATCHLIST=on). */
  watchlist: boolean;
  /** The screen language a new user starts with (ADAPTER_UI_LANGUAGE). */
  defaultLanguage?: string;
  /** The office agent (E30, ADAPTER_OFFICE_AGENT=on in workspace mode). */
  officeAgent: boolean;
  /** E33: relationship analysis exists on this box (GRAPH_URL); false hides its
   *  view. Undefined from an adapter before E33, which always offered it. */
  graph?: boolean;
};

function readPurpose(raw: unknown): AdapterPurposeConfig {
  const v = (raw ?? {}) as Record<string, unknown>;
  const mode = v.mode === "required" || v.mode === "optional" ? v.mode : "off";
  const fields = (Array.isArray(v.fields) ? v.fields : []).filter(
    (f): f is PurposeField => f === "case_ref" || f === "legal_basis",
  );
  return {
    mode,
    // An adapter from before the setting asks for both, either one enough.
    fields: fields.length ? fields : ["case_ref", "legal_basis"],
    require: v.require === "all" ? "all" : "any",
    legalBases: Array.isArray(v.legal_bases) ? v.legal_bases.map(String) : [],
    caseRefPattern: typeof v.case_ref_pattern === "string" ? v.case_ref_pattern : null,
    caseRefExample:
      typeof v.case_ref_example === "string" && v.case_ref_example ? v.case_ref_example : null,
    caseNumbering: v.case_numbering === true,
  };
}

/** A purpose value as the box reads it: whitespace runs collapse to one space. */
const purposeText = (value: string | undefined) =>
  (value ?? "").split(/\s+/).filter(Boolean).join(" ");

/** Whether a given (non-empty) field is acceptable to the box: the case reference
 *  matches ADAPTER_CASE_REF_PATTERN in full, the legal basis is an allowed one. */
function purposeFieldValid(config: AdapterPurposeConfig, field: PurposeField, value: string) {
  if (field === "legal_basis") {
    return !config.legalBases.length || config.legalBases.includes(value);
  }
  if (!config.caseRefPattern || config.caseNumbering) return true;
  try {
    return new RegExp(`^(?:${config.caseRefPattern})$`).test(value);
  } catch {
    return true; // the box checks it anyway
  }
}

/** Whether the purpose still has to be asked for: a required one is missing, or
 *  a given one would be refused (the box checks every given value, also when the
 *  purpose is optional), e.g. a case reference kept from before a pattern change. */
export function purposeIncomplete(config: AdapterPurposeConfig, value: RequestPurpose): boolean {
  if (config.mode === "off") return false;
  // A new case counts as given: the box issues its number with the first send.
  const newCase = config.caseNumbering && value.caseMode === "new";
  const given = config.fields.map((f) => {
    if (f === "case_ref" && newCase) return "new";
    return purposeText(f === "case_ref" ? value.caseRef : value.legalBasis);
  });
  if (config.fields.some((f, i) => given[i] && !purposeFieldValid(config, f, given[i]))) {
    return true;
  }
  if (config.mode !== "required") return false;
  return config.require === "all" ? !given.every(Boolean) : !given.some(Boolean);
}

function readApp(raw: unknown): AdapterApp {
  const v = (raw ?? {}) as Record<string, unknown>;
  const purpose = readPurpose(v.purpose);
  const defaultLanguage =
    typeof v.default_language === "string" && v.default_language ? v.default_language : undefined;
  const graph = typeof v.graph === "boolean" ? v.graph : undefined;
  // An adapter without the block is a workspace box.
  if (v.mode !== "analyst") {
    return {
      mode: "workspace",
      driveBrowser: true,
      quickActions: true,
      orchestrator: false,
      purpose,
      watchlist: false,
      defaultLanguage,
      officeAgent: v.office_agent === true,
      graph,
    };
  }
  return {
    mode: "analyst",
    driveBrowser: Boolean(v.drive_browser),
    quickActions: Boolean(v.quick_actions),
    orchestrator: Boolean(v.orchestrator),
    purpose,
    watchlist: v.watchlist === true,
    defaultLanguage,
    officeAgent: false,
    graph,
  };
}

export type AdapterStatus = {
  ok: boolean;
  uiReady: boolean;
  fsReady: boolean;
  features: string[];
  locked: boolean;
  voice: AdapterVoice;
  app?: AdapterApp;
  chatPolicy?: ChatPolicy;
  /** Release identity of the box (E01); null when the adapter predates it. */
  version?: BoxVersion | null;
  /** The shutdown or restart under way, as the box's status reports it. */
  shutdown?: BoxShutdown | null;
  error?: string;
};

/** Quick actions the adapter routes to a structured task (service._ACTIONS). */
export type AdapterAction =
  | "search"
  | "summary"
  | "report"
  | "tracking"
  | "presentation"
  | "memo"
  /** Whole-document analysis: the adapter reads the named file end to end. */
  | "analyze";

export type AdapterAskInput = {
  query: string;
  profile?: ChatProfile;
  topK?: number;
  lang?: string; // adapter expects a language NAME (English/Hungarian/Danish/German)
  drive?: string;
  user?: string;
  /** Explicit quick action (wins over a typed "#action" prefix in the query). */
  action?: AdapterAction;
  /** Only meaningful for the search action: filename lookup vs. grounded text. */
  mode?: "files" | "text";
  /** Quick-action dialog answers forwarded as PARAMETERS to the generator. */
  audience?: string;
  purpose?: string;
  coverage?: string;
  report_type?: string;
  aspect?: string;
  keywords?: string;
  outcome?: string;
  situation?: string;
  extra?: string;
  /** Source files picked in the drive dialog (adapter _answer files filter). */
  files?: string[];
  /** Search scope selection. May only NARROW what the box already granted;
   *  the adapter answers 403 for anything else. */
  drives?: string[];
  /** Where the request was started; only background runs join the job list. */
  origin?: "chat" | "background";
  /** Persistent thread the exchange belongs to; absent = the default thread. */
  conversationId?: string;
  /** E30 R-M3, the switch at the chat input: chat (default) or task. */
  officeMode?: "chat" | "task";
  /** false: the box does not look at whether the message is a task. */
  suggest?: boolean;
};

/** List-view entry of a persistent conversation thread (F1). */
export type AdapterConversationSummary = {
  id: string;
  title: string;
  title_source?: "" | "fallback" | "auto" | "user";
  /** The drive selection the thread was started with; [] = not narrowed. */
  drives?: string[];
  created_ts: number | null;
  updated_ts: number | null;
  turn_count: number;
  /** The case number of the conversation (the latest its requests named). */
  case_ref?: string | null;
};

export type AdapterConversationTurn = {
  role: "user" | "assistant";
  content: string;
  ts?: number;
  sources?: { chunk_id?: string | null; corpus_id?: string | null; source_path?: string | null }[];
  /** The assistant asked back (its options are chosen as the next message). */
  clarify?: boolean;
  /** E59: the answer is (card) or carries (offer) a task proposal; its state when read. */
  proposal_id?: string;
  proposal_kind?: "card" | "offer";
  proposalState?: AdapterProposalState;
};

export type AdapterProposalState =
  | { state: "pending"; proposal: OfficeProposal }
  | { state: "started"; jobId: string; query: string }
  | { state: "expired" };

function readProposalState(raw: unknown): AdapterProposalState | undefined {
  if (!raw || typeof raw !== "object") return undefined;
  const v = raw as Record<string, unknown>;
  if (v.state === "pending") {
    const proposal = readProposal(v.proposal);
    return proposal ? { state: "pending", proposal } : { state: "expired" };
  }
  if (v.state === "started") {
    return { state: "started", jobId: str(v.job_id), query: str(v.query) };
  }
  return { state: "expired" };
}

export type AdapterConversation = AdapterConversationSummary & {
  turns: AdapterConversationTurn[];
};

export type AdapterJobStatus =
  | "queued"
  | "running"
  | "done"
  | "error"
  | "cancelled"
  | "interrupted";

export type AdapterJobSummary = {
  job_id: string;
  status: AdapterJobStatus;
  /** "office_task" for an office agent task (E30); absent for analyses. */
  kind?: string | null;
  action?: AdapterAction | null;
  query?: string;
  /** Number of files the job was started on (the list); `files` comes with a single job. */
  file_count?: number;
  files?: string[];
  /** Chat questions (?origin=chat): the thread the question was asked in. */
  conversation_id?: string | null;
  created?: number;
  started?: number | null;
  finished?: number | null;
  seen_ts?: number | null;
  error?: string | null;
  progress_chars?: number;
  progress_tokens?: number;
  // Multi-step jobs (a full reading): the phase and done/total steps of it.
  progress_phase?: string | null;
  progress_done?: number;
  progress_total?: number;
  cancel_requested?: boolean;
  /** An office task's outcome once done: done, partial, question or empty. */
  task_status?: string | null;
  /** R-M13: the run an answered question went on in (the list shows that one). */
  answered_by?: string | null;
  /** R-M13: a refinement's task title and the task it refines. */
  title?: string | null;
  refines?: string | null;
  queue_position?: number | null;
  /** R-A1: server-side estimate of the time left (a band in seconds), or why there is none. */
  estimate?: AdapterTaskEstimate | null;
  /** F2: the schedule a run belongs to, and how it ended. */
  schedule_id?: string | null;
  schedule?: OfficeScheduleRun | null;
  /** The case number the task ran under (casenum.py). */
  case_ref?: string | null;
};

export type AdapterTaskEstimate =
  | { known: true; low: number; high: number; basis: string }
  | { known: false; reason: string };

export type AdapterGpuWait = {
  /** 1: next in turn at the machine GPU gate. */
  position: number;
  waiting: number | null;
  waited: number | null;
};

export type AdapterJobProgress = {
  phase: string | null;
  done: number;
  total: number;
  queuePosition: number | null;
  /** 35/5 (M1-4): the job's model call waits for its turn at the machine GPU gate. */
  gpuWait?: AdapterGpuWait | null;
};

export type AdapterJobSubmission = {
  jobId: string;
  status: AdapterJobStatus;
  queuePosition: number | null;
};

// This module runs in both worlds: in the browser (embedded UI + demo UI) every
// call is a relative /api/v1/... request, and on the server (SSR, demo proxy)
// it talks to the adapter directly with the VVS headers filled in from env.
const IS_BROWSER = typeof window !== "undefined";

/** True when the ViVeSecBox embedding installed its frame-socket transport. */
export function isEmbedded(): boolean {
  return Boolean((globalThis as { frameSocketFetcher?: unknown }).frameSocketFetcher);
}

/** True when the page talks to the Matrix tunnel gateway: inside the Matrix
 *  bootloader, or on the Office AI tile showing another app through its
 *  adapter's relay. The box's administration is reachable there too. */
export function isMatrixEmbed(): boolean {
  return isEmbedded() && Boolean(appTunnelPrefix());
}

// Embedded, requests must travel through the ViVeSecBox frame socket rather than
// the browser network stack — every call in this module goes through here. On a
// standalone box the login gate wants its CSRF token on state-changing calls and
// signals an expired session, which sends the browser to the login page.
export function apiFetch(input: string, init?: RequestInit): Promise<Response> {
  const asksNumber = typeof init?.body === "string" && init.body.includes('"case_mode":"new"');
  const sent = sendFetch(input, init);
  return asksNumber ? sent.then(noteIssuedCaseRef) : sent;
}

function sendFetch(input: string, init?: RequestInit): Promise<Response> {
  const tunnel = (globalThis as { frameSocketFetcher?: typeof fetch }).frameSocketFetcher;
  if (tunnel) {
    const [path, request] = tunnelRequest(input, init);
    return channelFetch(tunnel, path, withErrorsInBody(request))
      .then(errorFromBody)
      .catch(frameRejection);
  }
  if (!IS_BROWSER) return fetch(input, init);
  return fetch(input, withCsrf(init)).then((res) => {
    followAuthSignal(res);
    return res;
  });
}

const UI_PREFIX = "/api/v1/ui/";

/** The Matrix AI is reached under its own tunnel prefix (the Dokumentum AI owns
 *  /api/v1/ui/ on the same ViVeSecBox); its bootloader names it. Another app of
 *  the box chosen in the switcher has its own place under it (P4). The Office AI
 *  tile (P8) has no prefix, and its frame relays only /api/v1/ui/*, so there the
 *  readiness probe goes to /api/v1/ui/status; another app chosen on that tile
 *  goes through its adapter's relay, /api/v1/ui/matrix/. */
export function tunnelPath(input: string): string {
  const prefix = appTunnelPrefix();
  if (!prefix) {
    return input === "/api/v1/status" && __AIBOX_BOOT_APP__ === "office"
      ? `${UI_PREFIX}status`
      : input;
  }
  // Already a tunnel path (the auth admin calls): on the Office AI tile the
  // relay prefix itself starts with /api/v1/ui/, so it must not be added twice.
  if (input.startsWith(prefix)) return input;
  if (input.startsWith(UI_PREFIX)) return prefix + input.slice(UI_PREFIX.length);
  if (input === "/api/v1/status") return `${prefix}status`;
  return input;
}

// How the tunnel gateway takes the room the picker chose (its demo-config
// answer, MATRIX_TUNNEL_ROOM_CHOICE): in a header, or in the query for a
// ViVeSecBox tunnel that drops unknown headers. Off, it ignores both.
let tunnelRoomVia: "header" | "query" | "off" = "header";
const ROOM_HEADER = "X-Demo-Drive";
const ROOM_QUERY = "matrix_room";

/** The path and request for the frame socket: the tunnel path, and the
 *  picker's room moved into the query when the gateway wants it there. */
export function tunnelRequest(
  input: string,
  init?: RequestInit,
): [string, RequestInit | undefined] {
  const path = tunnelPath(input);
  if (tunnelRoomVia !== "query" || !init?.headers) return [path, init];
  const headers = new Headers(init.headers);
  const room = headers.get(ROOM_HEADER);
  if (!room) return [path, init];
  headers.delete(ROOM_HEADER);
  const sep = path.includes("?") ? "&" : "?";
  return [`${path}${sep}${ROOM_QUERY}=${encodeURIComponent(room)}`, { ...init, headers }];
}

function env(name: string): string | undefined {
  if (IS_BROWSER) return undefined;
  const proc = (globalThis as { process?: { env?: Record<string, string | undefined> } }).process;
  return proc?.env?.[name];
}

function adapterUrl(): string {
  // Relative in the browser: the ViVeSecBox tunnel (embedded) or the demo proxy
  // in src/server.ts is what forwards the request to the adapter.
  return IS_BROWSER ? "" : (env("ADAPTER_URL") ?? "http://127.0.0.1:80");
}

function demoDrive(): string {
  // Empty in the browser so no drive hint is sent unless the picker chose one —
  // the ViVeSecBox session decides, and the demo proxy fills in its own default.
  return env("ADAPTER_DEMO_DRIVE") ?? (IS_BROWSER ? "" : "/storage/drives/finance/");
}

/** The drive used when the caller does not pin one (box session default). */
export function defaultDrive(): string {
  return demoDrive();
}

function demoUser(): string {
  return env("ADAPTER_DEMO_USER") ?? (IS_BROWSER ? "" : "demo");
}

/** Root the ViVeSecBox mounts its drives under (adapter/corpus.py DRIVE_PREFIX). */
export function driveRoot(): string {
  return env("ADAPTER_DRIVE_PREFIX") ?? "/storage/drives";
}

/**
 * Demo/test only: lets the operator switch between the drives on the box. On a
 * real ViVeSecBox the drive comes from the session (VVS-Drive) and this must
 * stay off — hence opt-in, never a default. In the browser the demo proxy
 * answers /api/v1/ui/demo-config; embedded there is no such endpoint, so the
 * picker stays off.
 */
export function drivePickerEnabled(): boolean {
  return (env("ADAPTER_DEMO_DRIVE_PICKER") ?? "") === "1";
}

export type DemoConfig = {
  drive: string;
  driveRoot: string;
  picker: boolean;
  /** Standalone box: the rooms the signed-in user may open (from the identity token). */
  drives?: string[];
  /** Through the Matrix tunnel: how the gateway takes the picker's room. */
  room_via?: "header" | "query" | "off";
};

/** Demo-proxy config (or the Matrix tunnel gateway's); absent (404) when the UI
 *  runs embedded in the ViVeSecBox for the paired box. */
export async function adapterDemoConfig(): Promise<DemoConfig | null> {
  if (!IS_BROWSER) {
    return { drive: demoDrive(), driveRoot: driveRoot(), picker: drivePickerEnabled() };
  }
  // Embedded there is no demo proxy, so skip the call rather than provoke a 404.
  // The Matrix tunnel gateway answers it: the user's rooms on this box.
  if (isEmbedded() && !isMatrixEmbed()) return null;
  try {
    const res = await apiFetch("/api/v1/ui/demo-config", {
      signal: AbortSignal.timeout(4000),
    });
    if (!res.ok) return null;
    const config = (await res.json()) as DemoConfig;
    if (isMatrixEmbed()) {
      tunnelRoomVia =
        config.room_via === "query" || config.room_via === "header" ? config.room_via : "off";
    }
    return config;
  } catch {
    return null;
  }
}

function encodeDrive(drive: string): string {
  // urlsafe base64 of the UTF-8 path (matches corpus.decode_vvs_drive), without
  // depending on Buffer so the module stays browser-safe.
  const bytes = new TextEncoder().encode(drive);
  let binary = "";
  for (const b of bytes) binary += String.fromCharCode(b);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function vvsHeaders(drive: string, user: string): Record<string, string> {
  if (IS_BROWSER) {
    // The authoritative VVS-* headers are injected by the ViVeSecBox (embedded)
    // or by the demo proxy; only the picker's choice travels, as a hint.
    return {
      "Content-Type": "application/json",
      ...(drive ? { "X-Demo-Drive": drive } : {}),
    };
  }
  return {
    "Content-Type": "application/json",
    "VVS-Drive": encodeDrive(drive),
    "VVS-User": user,
    // Relayed on behalf of a browser: the adapter must not treat it as a
    // process on the box (see adapter-proxy.server.ts).
    "X-Forwarded-Host": "box-ui",
  };
}

const ASK_TIMEOUT_MS = 10_000;
const POLL_TIMEOUT_S = 25; // adapter bounds this to LONGPOLL_MAX (55s)
const POLL_HTTP_TIMEOUT_MS = (POLL_TIMEOUT_S + 10) * 1000;
const STATUS_TIMEOUT_MS = 4_000;
const FILES_TIMEOUT_MS = 10_000; // mirror lookup, no model involved
const MAX_POLLS = 30; // convenience ceiling only; durable jobs remain retrievable

class AdapterError extends Error {
  constructor(
    message: string,
    readonly status: number,
    /** The box's error code where it sends one apart from the message. */
    readonly code?: string,
    /** The paths a work-pack refusal names ({path, reason}). */
    readonly items?: { path: string; reason: string }[],
    /** R-K3: what a refused selection holds (a start over the file limit). */
    readonly coverage?: OfficeCoverage | null,
  ) {
    super(message);
    this.name = "AdapterError";
  }
}

export class AdapterJobContinuesError extends Error {
  constructor(readonly jobId: string) {
    super("The request continues in the background.");
    this.name = "AdapterJobContinuesError";
  }
}

async function safeJson(res: Response): Promise<Record<string, unknown>> {
  try {
    return (await res.json()) as Record<string, unknown>;
  } catch {
    return {};
  }
}

function readVoice(raw: unknown): AdapterVoice {
  const v = (raw ?? {}) as Record<string, unknown>;
  return { stt: Boolean(v.stt), tts: Boolean(v.tts) };
}

/** POST /api/v1/status — readiness probe (ui-ready / fs-ready / features). */
export async function adapterStatus(): Promise<AdapterStatus> {
  const offline: AdapterStatus = {
    ok: false,
    uiReady: false,
    fsReady: false,
    features: [],
    locked: true,
    voice: { stt: false, tts: false },
  };
  try {
    const res = await apiFetch(`${adapterUrl()}/api/v1/status`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
      signal: AbortSignal.timeout(STATUS_TIMEOUT_MS),
    });
    if (!res.ok) return { ...offline, error: `status HTTP ${res.status}` };
    const j = await safeJson(res);
    return {
      ok: Boolean(j.ok),
      // snake_case is canonical (aibox_more3 §2); dash keys read as fallback
      // for older adapter builds during the transition.
      uiReady: Boolean(j.ui_ready ?? j["ui-ready"]),
      fsReady: Boolean(j.fs_ready ?? j["fs-ready"]),
      features: Array.isArray(j.features) ? (j.features as string[]) : [],
      locked: Boolean(j.storage_locked ?? j.locked),
      voice: readVoice(j.voice),
      app: readApp(j.app),
      chatPolicy: j.chat_policy as ChatPolicy | undefined,
      version: readBoxVersion(j.version),
      shutdown: readBoxShutdown(j.shutdown),
    };
  } catch (err) {
    return { ...offline, error: err instanceof Error ? err.message : "adapter unreachable" };
  }
}

export type SessionInfo = {
  drive: string;
  /** False when the ViVeSecBox named no drive and the caller is granted none. */
  driveSelected: boolean;
  user: string;
  name: string;
  roles: string[];
  /** On the tile of a paired box: the local account the ViVeSecBox user acts
   *  with (created on first use, like the Matrix's tunnel sign-in). */
  account: EmbeddedAccount | null;
};

/** The box's local account the embedded page acts as. */
export type EmbeddedAccount = { username: string; displayName: string; roles: string[] };

function parseAccount(raw: unknown): EmbeddedAccount | null {
  if (!raw || typeof raw !== "object") return null;
  const a = raw as { username?: unknown; display_name?: unknown; roles?: unknown };
  if (typeof a.username !== "string" || !a.username) return null;
  return {
    username: a.username,
    displayName: typeof a.display_name === "string" ? a.display_name : "",
    roles: Array.isArray(a.roles) ? a.roles.map(String) : [],
  };
}

/** The local account of the embedded page: in the Matrix bootloader the
 *  tunnel's (the session itself), on a paired box's tile the ViVeSecBox user's
 *  account; null when the page has none (the ViVeSecBox's directory roles
 *  never count as the box's). */
export function embeddedAccount(s: SessionInfo): EmbeddedAccount | null {
  if (s.account) return s.account;
  if (isMatrixEmbed()) return { username: s.user, displayName: s.name, roles: s.roles };
  return null;
}

let sessionRequest: Promise<SessionInfo> | null = null;

async function fetchSession(): Promise<SessionInfo> {
  try {
    const res = await apiFetch(`${adapterUrl()}/api/v1/ui/init`, {
      signal: AbortSignal.timeout(STATUS_TIMEOUT_MS),
    });
    if (!res.ok) {
      const body = await safeJson(res);
      throw new AdapterError(
        typeof body.error === "string" && body.error ? body.error : `ui/init HTTP ${res.status}`,
        res.status,
      );
    }
    const j = await safeJson(res);
    const identity = (j.identity ?? {}) as { roles?: unknown; name?: unknown; account?: unknown };
    return {
      drive: typeof j.drive === "string" ? j.drive : "",
      driveSelected: j.drive_selected !== false,
      user: typeof j.user === "string" ? j.user : "",
      name: typeof identity.name === "string" ? identity.name : "",
      roles: Array.isArray(identity.roles) ? identity.roles.map(String) : [],
      account: parseAccount(identity.account),
    };
  } catch (err) {
    // A failed handshake must not be remembered: the box being unreachable at
    // page load would otherwise pin the session to "no drive" for good, and
    // every drive-bound feature would stay dead after the connection returns.
    sessionRequest = null;
    throw err;
  }
}

/**
 * GET /api/v1/ui/init — VVS handshake. The browser never sees the VVS-Drive and
 * VVS-User headers the box injects, so this is the only way it learns which
 * drive it is bound to and who is signed in. Cached once it has succeeded;
 * a failure is retried on the next call.
 */
export function adapterSession(): Promise<SessionInfo> {
  sessionRequest ??= fetchSession();
  return sessionRequest;
}

/** The box's local account a ViVeSecBox user is (or would be) linked to (P3). */
export type LinkedAccount = { username: string | null; displayName: string };

/** Thrown by the link calls; `code` is the adapter's error code. */
export class LinkCallError extends Error {
  constructor(
    readonly code: string,
    readonly status: number,
  ) {
    super(code);
  }
}

async function linkRequest(action: string, body: Record<string, unknown>): Promise<LinkedAccount> {
  const res = await apiFetch(`${adapterUrl()}/api/v1/ui/link/${action}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(FILES_TIMEOUT_MS),
  });
  const j = await safeJson(res);
  if (!res.ok) {
    throw new LinkCallError(typeof j.error === "string" ? j.error : "unavailable", res.status);
  }
  return {
    username: typeof j.username === "string" && j.username ? j.username : null,
    displayName: typeof j.display_name === "string" ? j.display_name : "",
  };
}

/**
 * Linking from the ViVeSecBox side (paired box): the signed-in ViVeSecBox user
 * types the code its local account made, checks whose account it is, then
 * approves. Only over the ViVeSecBox's channel; elsewhere the calls are 404.
 */
export const linkStatus = () => linkRequest("status", {});
export const linkPreview = (code: string) => linkRequest("preview", { code });
export const linkConfirm = (code: string) => linkRequest("confirm", { code });

export type AdapterScopeDrive = { path: string; name: string; active: boolean };
/** The user's "Search in" choice, kept on the box per user (R-K5, R-A2). */
export type AdapterSearchChoice = { mode: "active" | "all" | "pick"; drives: string[] };
export type AdapterScope = {
  ok: boolean;
  activeDrive: string;
  source: string;
  drives: AdapterScopeDrive[];
  /** The box named no drive: the user may pick the active one (R-K5). */
  choosable: boolean;
  /** The active drive is the user's pick. */
  chosen: boolean;
  /** The stored "Search in" choice (null: none); undefined from a box that
   *  does not keep it, where the browser keeps it as before. */
  search?: AdapterSearchChoice | null;
  /** AC9: a folder or file whose name starts with one of these (case and
   *  accents folded) is left out of the search; [] from an older box. */
  excludeMarkers: string[];
};

function readSearchChoice(value: unknown): AdapterSearchChoice | null | undefined {
  if (value === undefined) return undefined;
  if (!value || typeof value !== "object") return null;
  const v = value as Record<string, unknown>;
  if (v.mode !== "active" && v.mode !== "all" && v.mode !== "pick") return null;
  const drives = Array.isArray(v.drives) ? v.drives.map(String) : [];
  return { mode: v.mode, drives };
}

/**
 * GET /api/v1/ui/scope — the drives this session may search. The entitlement
 * never passes through the browser, so the UI cannot derive it locally.
 */
export async function adapterScope(input?: {
  drive?: string;
  user?: string;
}): Promise<AdapterScope> {
  const drive = input?.drive ?? demoDrive();
  const user = input?.user ?? demoUser();
  const empty: AdapterScope = {
    ok: false,
    activeDrive: drive,
    source: "",
    drives: [],
    choosable: false,
    chosen: false,
    excludeMarkers: [],
  };
  try {
    const res = await apiFetch(`${adapterUrl()}/api/v1/ui/scope`, {
      headers: vvsHeaders(drive, user),
      signal: AbortSignal.timeout(STATUS_TIMEOUT_MS),
    });
    if (!res.ok) return empty;
    const j = await safeJson(res);
    const drives = Array.isArray(j.drives) ? j.drives : [];
    return {
      ok: true,
      activeDrive: typeof j.active_drive === "string" ? j.active_drive : drive,
      source: typeof j.source === "string" ? j.source : "",
      drives: drives.map((d: Record<string, unknown>) => ({
        path: String(d.path ?? ""),
        name: String(d.name ?? ""),
        active: Boolean(d.active),
      })),
      choosable: j.choosable === true,
      chosen: j.chosen === true,
      search: readSearchChoice(j.search),
      excludeMarkers: Array.isArray(j.exclude_markers)
        ? j.exclude_markers.filter((m: unknown) => typeof m === "string" && m)
        : [],
    };
  } catch {
    return empty;
  }
}

/**
 * POST /api/v1/ui/scope/search — keeps the user's "Search in" choice on the box
 * (per user). A preference, never a grant: a pick may only name drives the box
 * grants (403 otherwise), and every request is still narrowed on its own.
 */
export async function adapterSaveSearchChoice(input: {
  choice: AdapterSearchChoice;
  drive?: string;
  user?: string;
}): Promise<AdapterSearchChoice | null> {
  const res = await apiFetch(`${adapterUrl()}/api/v1/ui/scope/search`, {
    method: "POST",
    headers: vvsHeaders(input.drive ?? demoDrive(), input.user ?? demoUser()),
    body: JSON.stringify(input.choice),
    signal: AbortSignal.timeout(STATUS_TIMEOUT_MS),
  });
  const j = await safeJson(res);
  if (!res.ok) {
    throw new AdapterError(
      typeof j.error === "string" ? j.error : `ui/scope/search HTTP ${res.status}`,
      res.status,
      typeof j.error === "string" ? j.error : undefined,
    );
  }
  return readSearchChoice(j.search) ?? null;
}

/** One effective company fact as every user may read it (R-A2). */
export type AdapterCompanyFact = { group: string; field: string; label: string; value: string };
export type AdapterLogoMeta = {
  format: string;
  contentType: string;
  width: number;
  height: number;
  size: number;
  sha256: string;
};
export type AdapterCompanyView = {
  configured: boolean;
  facts: AdapterCompanyFact[];
  schema: { id: string; label: string; fields: { id: string; label: string }[] }[];
  logo: AdapterLogoMeta | null;
  /** The caller administers the profile (the administration page edits it). */
  editable: boolean;
};

export function readLogoMeta(value: unknown): AdapterLogoMeta | null {
  if (!value || typeof value !== "object") return null;
  const v = value as Record<string, unknown>;
  return {
    format: String(v.format ?? ""),
    contentType: String(v.content_type ?? ""),
    width: Number(v.width) || 0,
    height: Number(v.height) || 0,
    size: Number(v.size) || 0,
    sha256: String(v.sha256 ?? ""),
  };
}

async function companyCall(path: string): Promise<Record<string, unknown>> {
  const res = await apiFetch(`${adapterUrl()}/api/v1/ui/company/${path}`, {
    method: "POST",
    headers: vvsHeaders(demoDrive(), demoUser()),
    body: "{}",
    signal: AbortSignal.timeout(FILES_TIMEOUT_MS),
  });
  const j = await safeJson(res);
  if (!res.ok) {
    const code = typeof j.error === "string" ? j.error : undefined;
    throw new AdapterError(code ?? `ui/company/${path} HTTP ${res.status}`, res.status, code);
  }
  return j;
}

/** POST /api/v1/ui/company/view — the effective company facts the caller may
 *  read (the box filters them by the caller's clearance), read-only. */
export async function adapterCompanyView(): Promise<AdapterCompanyView> {
  const j = await companyCall("view");
  const facts = Array.isArray(j.facts) ? (j.facts as Record<string, unknown>[]) : [];
  const schema = Array.isArray(j.schema) ? (j.schema as Record<string, unknown>[]) : [];
  return {
    configured: j.configured === true,
    facts: facts.map((f) => ({
      group: String(f.group ?? ""),
      field: String(f.field ?? ""),
      label: String(f.label ?? ""),
      value: String(f.value ?? ""),
    })),
    schema: schema.map((g) => ({
      id: String(g.id ?? ""),
      label: String(g.label ?? ""),
      fields: (Array.isArray(g.fields) ? (g.fields as Record<string, unknown>[]) : []).map((f) => ({
        id: String(f.id ?? ""),
        label: String(f.label ?? ""),
      })),
    })),
    logo: readLogoMeta(j.logo),
    editable: j.editable === true,
  };
}

/** POST /api/v1/ui/company/logo — the organisation's logo as a data: URL, or
 *  null when there is none. */
export async function adapterCompanyLogo(): Promise<string | null> {
  try {
    const j = await companyCall("logo");
    const type = typeof j.content_type === "string" ? j.content_type : "";
    const data = typeof j.content_b64 === "string" ? j.content_b64 : "";
    if (!/^image\/(png|jpeg)$/.test(type) || !data) return null;
    return `data:${type};base64,${data}`;
  } catch (error) {
    if (error instanceof AdapterError && error.status === 404) return null;
    throw error;
  }
}

/**
 * POST /api/v1/ui/scope/active — the user picks the active drive when the box
 * named none (R-K5); "" forgets the pick. The box keeps it per user and only
 * accepts a drive it grants (403 otherwise, 409 when the box named a drive).
 * In the body: the tile's frame socket passes no custom header.
 */
export async function adapterChooseActiveDrive(input: {
  choice: string;
  drive?: string;
  user?: string;
}): Promise<{ activeDrive: string; chosen: boolean }> {
  const res = await apiFetch(`${adapterUrl()}/api/v1/ui/scope/active`, {
    method: "POST",
    headers: vvsHeaders(input.drive ?? demoDrive(), input.user ?? demoUser()),
    body: JSON.stringify({ drive: input.choice }),
    signal: AbortSignal.timeout(STATUS_TIMEOUT_MS),
  });
  const j = await safeJson(res);
  if (!res.ok) {
    throw new AdapterError(
      typeof j.error === "string" ? j.error : `ui/scope/active HTTP ${res.status}`,
      res.status,
      typeof j.error === "string" ? j.error : undefined,
    );
  }
  return {
    activeDrive: typeof j.active_drive === "string" ? j.active_drive : "",
    chosen: j.chosen === true,
  };
}

/** The user's own profile (F1): background the assistant gets, written by the user. */
export type AdapterUserProfile = {
  name: string;
  role: string;
  unit: string;
  responsibilities: string;
  tasks: string[];
  style: "" | "concise" | "detailed" | "bullets";
  address: "" | "informal" | "formal";
  language: "" | "hu" | "en" | "de" | "da";
  language_always: boolean;
};

export type AdapterUserProfileState = {
  revision: number;
  profile: AdapterUserProfile;
  /** The box's verdict: does the profile say anything (user_profile.is_filled)? */
  filled?: boolean;
  /** A short hash of the caller, for per-user session state; never the user id. */
  owner?: string;
  /** F1 "Later": the user put the reminder off and the box keeps it quiet for a while. */
  snoozed?: boolean;
};

/**
 * POST /api/v1/ui/profile/get | save — always the caller's own profile; the box
 * takes no user parameter. A save names the revision it was made on (409
 * profile_changed when another window saved in between; 400 invalid_profile
 * with the `field`, which becomes the error's message).
 */
async function userProfileCall(
  operation: "get" | "save" | "snooze",
  body: Record<string, unknown>,
): Promise<AdapterUserProfileState> {
  const res = await apiFetch(`${adapterUrl()}/api/v1/ui/profile/${operation}`, {
    method: "POST",
    headers: vvsHeaders(demoDrive(), demoUser()),
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(FILES_TIMEOUT_MS),
  });
  const j = await safeJson(res);
  if (!res.ok || !j.profile) {
    const code = typeof j.error === "string" ? j.error : undefined;
    throw new AdapterError(
      typeof j.field === "string"
        ? j.field
        : (code ?? `ui/profile/${operation} HTTP ${res.status}`),
      res.status,
      code,
    );
  }
  return {
    revision: typeof j.revision === "number" ? j.revision : 0,
    profile: j.profile as AdapterUserProfile,
    filled: typeof j.filled === "boolean" ? j.filled : undefined,
    owner: typeof j.owner === "string" ? j.owner : undefined,
    snoozed: typeof j.snoozed === "boolean" ? j.snoozed : undefined,
  };
}

export function adapterGetUserProfile(): Promise<AdapterUserProfileState> {
  return userProfileCall("get", {});
}

/** The "Later" of the profile reminder: the box keeps it quiet for this user. */
export function adapterSnoozeProfileReminder(): Promise<AdapterUserProfileState> {
  return userProfileCall("snooze", {});
}

export function adapterSaveUserProfile(
  profile: AdapterUserProfile,
  base: number,
): Promise<AdapterUserProfileState> {
  return userProfileCall("save", { profile, base });
}

/**
 * Agentic query over the async long-poll channel: submit the job (/ui/ask),
 * then bounded long-poll (/ui/poll) until it completes. The VVS-Drive header is
 * the mandatory corpus hard filter.
 */
/**
 * Concept 5.2: the case reference / legal basis the current queries are for.
 * Set by the UI and sent with every content query (questions, file-name search,
 * graph calls); the box decides whether it is required (/status app.purpose).
 */
export type RequestPurpose = {
  caseRef?: string;
  legalBasis?: string;
  /** With a numbering box: "new" -- the box issues the next number with this
   *  request (`caseRef` is then not sent); "existing" -- `caseRef` continues a case. */
  caseMode?: "new" | "existing";
};
let requestPurpose: RequestPurpose = {};
const caseRefListeners = new Set<(caseRef: string) => void>();
export function setRequestPurpose(next: RequestPurpose) {
  requestPurpose = { ...next };
}
/** Called when the box issued the number of a new case (`case_ref_issued` in the
 *  reply to the first request). The purpose switches to that number at once, so
 *  the next request continues the case instead of asking for another number. */
export function onCaseRefIssued(listener: (caseRef: string) => void): () => void {
  caseRefListeners.add(listener);
  return () => caseRefListeners.delete(listener);
}
function noteIssuedCaseRef(res: Response): Response {
  const type = res.headers.get("content-type");
  if (type && !type.includes("json")) return res;
  void res
    .clone()
    .json()
    .then((body: { case_ref_issued?: unknown }) => {
      const issued = body?.case_ref_issued;
      if (typeof issued !== "string" || !issued) return;
      requestPurpose = { ...requestPurpose, caseRef: issued, caseMode: "existing" };
      caseRefListeners.forEach((listener) => listener(issued));
    })
    .catch(() => undefined);
  return res;
}
export function purposeFields() {
  const asksNumber = requestPurpose.caseMode === "new";
  return {
    case_ref: asksNumber ? undefined : requestPurpose.caseRef || undefined,
    case_mode: requestPurpose.caseMode || undefined,
    legal_basis: requestPurpose.legalBasis || undefined,
  };
}

function jobScope(input: Pick<AdapterAskInput, "drive" | "user">) {
  const drive = input.drive ?? demoDrive();
  const user = input.user ?? demoUser();
  return { drive, user, headers: vvsHeaders(drive, user) };
}

export async function adapterSubmitJob(input: AdapterAskInput): Promise<AdapterJobSubmission> {
  const { headers } = jobScope(input);
  const askRes = await apiFetch(`${adapterUrl()}/api/v1/ui/ask`, {
    method: "POST",
    headers,
    body: JSON.stringify({
      query: input.query,
      profile: input.profile,
      top_k: input.topK ?? (input.action ? undefined : 5),
      lang: input.lang,
      action: input.action,
      mode: input.mode,
      audience: input.audience,
      purpose: input.purpose,
      coverage: input.coverage,
      report_type: input.report_type,
      aspect: input.aspect,
      keywords: input.keywords,
      outcome: input.outcome,
      situation: input.situation,
      extra: input.extra,
      files: input.files?.length ? input.files : undefined,
      drives: input.drives?.length ? input.drives : undefined,
      origin: input.origin ?? "chat",
      conversation_id: input.conversationId || undefined,
      office_mode: input.officeMode,
      suggest: input.suggest === false ? false : undefined,
      ...purposeFields(),
    }),
    signal: AbortSignal.timeout(ASK_TIMEOUT_MS),
  });
  if (askRes.status !== 202) {
    const body = await safeJson(askRes);
    throw new AdapterError((body.error as string) ?? `ui/ask HTTP ${askRes.status}`, askRes.status);
  }
  const ask = await safeJson(askRes);
  const jobId = ask.job_id as string | undefined;
  if (!jobId) throw new AdapterError("ui/ask returned no job_id", 502);
  return {
    jobId,
    status: (ask.job_status as AdapterJobStatus | undefined) ?? "queued",
    queuePosition: typeof ask.queue_position === "number" ? ask.queue_position : null,
  };
}

function answerFromJson(j: Record<string, unknown>): AdapterAnswer {
  return {
    ok: Boolean(j.ok),
    drive: j.drive as string | undefined,
    user: j.user as string | undefined,
    corpus_id: j.corpus_id as string | undefined,
    answer: (j.answer as string) ?? "",
    backend: j.backend as string | undefined,
    action: (j.action as string | undefined) ?? null,
    profile: j.profile === "hybrid" ? "hybrid" : "grounded",
    audit_id: j.audit_id as string | undefined,
    confidence: (j.confidence as AdapterConfidence | undefined) ?? undefined,
    files: Array.isArray(j.files)
      ? (j.files as { path: string; mtime: number | null; size: number | null }[])
      : undefined,
    citations: Array.isArray(j.citations) ? (j.citations as AdapterCitation[]) : [],
    hits: Array.isArray(j.hits) ? (j.hits as AdapterHit[]) : [],
    error: j.error as string | undefined,
    clarify: j.clarify === true,
    investigations: investigationsOf(j.graph),
    suggestions: suggestionsOf(j.suggestions),
    observations: observationsOf(j.observations),
    officeProposal: readProposal(j.office_proposal) ?? undefined,
    officeOffer: readOffer(j.office_offer),
    sample: strOrNull(j.sample) ?? undefined,
  };
}

export async function adapterPollJob(
  jobId: string,
  scope: Pick<AdapterAskInput, "drive" | "user"> = {},
  timeout = 0,
): Promise<{
  status: AdapterJobStatus;
  answer?: AdapterAnswer;
  queuePosition: number | null;
  progress?: AdapterJobProgress;
}> {
  const { headers } = jobScope(scope);
  const pollRes = await apiFetch(`${adapterUrl()}/api/v1/ui/poll`, {
    method: "POST",
    headers,
    body: JSON.stringify({ job_id: jobId, timeout }),
    signal: AbortSignal.timeout((Math.max(0, timeout) + 10) * 1000),
  });
  const j = await safeJson(pollRes);
  if (pollRes.status >= 400) {
    throw new AdapterError((j.error as string) ?? `ui/poll HTTP ${pollRes.status}`, pollRes.status);
  }
  if (j.status === "pending") {
    const queuePosition = typeof j.queue_position === "number" ? j.queue_position : null;
    return {
      status: (j.job_status as AdapterJobStatus | undefined) ?? "running",
      queuePosition,
      progress: {
        phase: typeof j.progress_phase === "string" ? j.progress_phase : null,
        done: typeof j.progress_done === "number" ? j.progress_done : 0,
        total: typeof j.progress_total === "number" ? j.progress_total : 0,
        queuePosition,
        gpuWait: gpuWaitOf(j.gpu_wait),
      },
    };
  }
  return {
    status: j.status as AdapterJobStatus,
    answer: answerFromJson(j),
    queuePosition: null,
  };
}

function gpuWaitOf(value: unknown): AdapterGpuWait | null {
  if (!value || typeof value !== "object") return null;
  const v = value as Record<string, unknown>;
  if (typeof v.position !== "number" || v.position < 1) return null;
  return {
    position: v.position,
    waiting: typeof v.waiting === "number" ? v.waiting : null,
    waited: typeof v.waited === "number" ? v.waited : null,
  };
}

/** The next long-poll: short while the job reports a phase or waits for the GPU, so the
 *  user sees it move. */
function pollTimeout(progress?: AdapterJobProgress): number {
  return progress?.phase || progress?.gpuWait ? 5 : POLL_TIMEOUT_S;
}

/** The caller's tasks kept under its other granted drives (R-K10). */
export type AdapterTasksElsewhere = { drive: string; count: number }[];

export async function adapterListJobs(
  scope: Pick<AdapterAskInput, "drive" | "user"> = {},
  origin: "background" | "chat" = "background",
): Promise<AdapterJobSummary[] | null> {
  const page = await adapterJobsPage(scope, origin);
  return page ? page.jobs : null;
}

/** The job list with the drives that hold the caller's other tasks; null when
 *  the box has no job store. POST with the choices in the body: the tile drops
 *  a GET's query string. `caseRef` keeps the tasks of that case only. */
export async function adapterJobsPage(
  scope: Pick<AdapterAskInput, "drive" | "user"> = {},
  origin: "background" | "chat" = "background",
  caseRef?: string,
): Promise<{ jobs: AdapterJobSummary[]; elsewhere: AdapterTasksElsewhere } | null> {
  const { headers } = jobScope(scope);
  const res = await apiFetch(`${adapterUrl()}/api/v1/ui/jobs/list`, {
    method: "POST",
    headers,
    body: JSON.stringify({ origin, case_ref: caseRef || undefined }),
  });
  const body = await safeJson(res);
  // Only the adapter's own 404 means "this box has no job store". A 404 from
  // an intermediary (tunnel / proxy while the box is unreachable) is a
  // transient failure and must not switch background jobs off for the session.
  if (res.status === 404 && typeof body.error === "string" && body.error.startsWith("Not found")) {
    return null;
  }
  if (!res.ok)
    throw new AdapterError((body.error as string) ?? `ui/jobs HTTP ${res.status}`, res.status);
  const elsewhere = Array.isArray(body.elsewhere)
    ? (body.elsewhere as Record<string, unknown>[])
        .filter((item) => typeof item.drive === "string" && typeof item.count === "number")
        .map((item) => ({ drive: item.drive as string, count: item.count as number }))
    : [];
  return { jobs: Array.isArray(body.jobs) ? (body.jobs as AdapterJobSummary[]) : [], elsewhere };
}

export async function adapterGetJob(
  jobId: string,
  scope: Pick<AdapterAskInput, "drive" | "user"> = {},
): Promise<{ summary: AdapterJobSummary; answer?: AdapterAnswer }> {
  const { headers } = jobScope(scope);
  const res = await apiFetch(`${adapterUrl()}/api/v1/ui/jobs/get`, {
    method: "POST",
    headers,
    body: JSON.stringify({ job_id: jobId }),
  });
  const body = await safeJson(res);
  if (!res.ok)
    throw new AdapterError((body.error as string) ?? `ui/jobs/get HTTP ${res.status}`, res.status);
  const job = (body.job ?? {}) as Record<string, unknown>;
  const request = (job.request ?? {}) as Record<string, unknown>;
  return {
    summary: {
      job_id: String(job.job_id ?? jobId),
      status: job.status as AdapterJobStatus,
      action: (request.action as AdapterAction | null | undefined) ?? null,
      query: request.query as string | undefined,
      files: Array.isArray(request.files) ? (request.files as string[]) : undefined,
      created: job.created as number | undefined,
      started: job.started as number | null | undefined,
      finished: job.finished as number | null | undefined,
      seen_ts: job.seen_ts as number | null | undefined,
      error: job.error as string | null | undefined,
      case_ref: caseRefOfRequest(request),
    },
    answer: job.result ? answerFromJson(job.result as Record<string, unknown>) : undefined,
  };
}

/** The case number a job's request carried (`request.purpose.case_ref`). */
function caseRefOfRequest(request: Record<string, unknown>): string | null {
  const purpose = request.purpose;
  const ref =
    purpose && typeof purpose === "object" ? (purpose as { case_ref?: unknown }).case_ref : null;
  return typeof ref === "string" && ref ? ref : null;
}

async function adapterJobMutation(
  operation: "seen" | "cancel" | "delete",
  jobId: string,
  scope: Pick<AdapterAskInput, "drive" | "user"> = {},
): Promise<Record<string, unknown>> {
  const { headers } = jobScope(scope);
  const res = await apiFetch(`${adapterUrl()}/api/v1/ui/jobs/${operation}`, {
    method: "POST",
    headers,
    body: JSON.stringify({ job_id: jobId }),
  });
  const body = await safeJson(res);
  if (!res.ok)
    throw new AdapterError(
      (body.error as string) ?? `ui/jobs/${operation} HTTP ${res.status}`,
      res.status,
    );
  return body;
}

export function adapterMarkJobSeen(
  jobId: string,
  scope: Pick<AdapterAskInput, "drive" | "user"> = {},
) {
  return adapterJobMutation("seen", jobId, scope);
}

export function adapterCancelJob(
  jobId: string,
  scope: Pick<AdapterAskInput, "drive" | "user"> = {},
) {
  return adapterJobMutation("cancel", jobId, scope);
}

/** Drop a finished run from the job list. The box refuses (409) while the job
 *  is still queued or running -- cancel it first. */
export function adapterDeleteJob(
  jobId: string,
  scope: Pick<AdapterAskInput, "drive" | "user"> = {},
) {
  return adapterJobMutation("delete", jobId, scope);
}

// Persistent conversation threads (F1). Every call is a POST with the
// parameters in the body: the ViVeSecBox tunnel drops query strings. A thread
// is only visible to the (user, scope, profile) that created it; anything else
// answers 404, which the UI treats as "fall back to the default thread". The
// list does not depend on the drive selection: each thread keeps the one it was
// created with (`drives`) and can only be continued under it (409 otherwise).
type ConversationScope = Pick<AdapterAskInput, "drive" | "user" | "profile" | "drives">;

async function conversationCall(
  operation: "list" | "create" | "get" | "rename" | "delete",
  body: Record<string, unknown>,
  scope: ConversationScope,
): Promise<{ status: number; body: Record<string, unknown> }> {
  const { headers } = jobScope(scope);
  const res = await apiFetch(`${adapterUrl()}/api/v1/ui/conversations/${operation}`, {
    method: "POST",
    headers,
    body: JSON.stringify({
      ...body,
      profile: scope.profile,
      drives: scope.drives?.length ? scope.drives : undefined,
    }),
    signal: AbortSignal.timeout(FILES_TIMEOUT_MS),
  });
  return { status: res.status, body: await safeJson(res) };
}

/** Null means this box has no conversation store (older adapter build). */
export async function adapterListConversations(
  scope: ConversationScope = {},
): Promise<AdapterConversationSummary[] | null> {
  const page = await adapterConversationsPage(scope);
  return page ? page.conversations : null;
}

/** The thread list and how many of the caller's threads stay hidden here
 *  because they were built over drives this scope does not cover (R-K10). */
export async function adapterConversationsPage(
  scope: ConversationScope = {},
): Promise<{ conversations: AdapterConversationSummary[]; hidden: number } | null> {
  const { status, body } = await conversationCall("list", {}, scope);
  if (status === 404 && typeof body.error === "string" && body.error.startsWith("Not found")) {
    return null;
  }
  if (status >= 400) {
    throw new AdapterError((body.error as string) ?? `conversations/list HTTP ${status}`, status);
  }
  return {
    conversations: Array.isArray(body.conversations)
      ? (body.conversations as AdapterConversationSummary[])
      : [],
    hidden: typeof body.hidden === "number" ? body.hidden : 0,
  };
}

export async function adapterCreateConversation(
  scope: ConversationScope = {},
  title?: string,
): Promise<AdapterConversation> {
  const { status, body } = await conversationCall("create", title ? { title } : {}, scope);
  if (status >= 400 || !body.conversation) {
    throw new AdapterError((body.error as string) ?? `conversations/create HTTP ${status}`, status);
  }
  return body.conversation as AdapterConversation;
}

/** Null when the id is unknown to this (user, scope, profile) — never throws for 404. */
export async function adapterGetConversation(
  conversationId: string,
  scope: ConversationScope = {},
): Promise<AdapterConversation | null> {
  const { status, body } = await conversationCall(
    "get",
    { conversation_id: conversationId },
    scope,
  );
  if (status === 404) return null;
  if (status >= 400 || !body.conversation) {
    throw new AdapterError((body.error as string) ?? `conversations/get HTTP ${status}`, status);
  }
  return {
    ...(body.conversation as AdapterConversation),
    turns: ((body.conversation as AdapterConversation).turns ?? []).map((turn) => {
      const raw = (turn as { proposal_state?: unknown }).proposal_state;
      return raw ? { ...turn, proposalState: readProposalState(raw) } : turn;
    }),
  };
}

export async function adapterRenameConversation(
  conversationId: string,
  title: string,
  scope: ConversationScope = {},
): Promise<void> {
  const { status, body } = await conversationCall(
    "rename",
    { conversation_id: conversationId, title },
    scope,
  );
  if (status >= 400) {
    throw new AdapterError((body.error as string) ?? `conversations/rename HTTP ${status}`, status);
  }
}

export async function adapterDeleteConversation(
  conversationId: string,
  scope: ConversationScope = {},
): Promise<void> {
  const { status, body } = await conversationCall(
    "delete",
    { conversation_id: conversationId },
    scope,
  );
  if (status >= 400 && status !== 404) {
    throw new AdapterError((body.error as string) ?? `conversations/delete HTTP ${status}`, status);
  }
}

export async function adapterAsk(
  input: AdapterAskInput,
  onProgress?: (progress: AdapterJobProgress) => void,
  options: AdapterAskOptions = {},
): Promise<AdapterAnswer> {
  const submitted = await adapterSubmitJob(input);
  options.onSubmitted?.(submitted.jobId);
  if (options.untilDone) return adapterFollowJob(submitted.jobId, input, onProgress);
  // A time budget, not a count: a job reporting its phase is polled more often.
  const deadline = Date.now() + MAX_POLLS * POLL_TIMEOUT_S * 1000;
  let timeout = 5; // short at first, so a long job shows its phase early
  while (Date.now() < deadline) {
    const polled = await adapterPollJob(submitted.jobId, input, timeout);
    if (polled.answer) return polled.answer;
    if (polled.progress && onProgress) onProgress(polled.progress);
    timeout = pollTimeout(polled.progress);
  }
  throw new AdapterJobContinuesError(submitted.jobId);
}

export type AdapterAskOptions = {
  /** Called with the job id as soon as the box accepted the question. */
  onSubmitted?: (jobId: string) => void;
  /** Follow the job until it ends (a chat question) instead of handing it to
   *  the job list after the poll budget. */
  untilDone?: boolean;
};

const FOLLOW_RETRIES = 6;
const FOLLOW_RETRY_MS = 5_000;

/** Long-polls one job until it ends, however long it runs. A few failed polls
 *  in a row (a tunnel hiccup, a restarting UI server) are waited out; an
 *  unknown job or a lasting outage ends the wait with the error. */
export async function adapterFollowJob(
  jobId: string,
  scope: Pick<AdapterAskInput, "drive" | "user"> = {},
  onProgress?: (progress: AdapterJobProgress) => void,
): Promise<AdapterAnswer> {
  let timeout = 5;
  let failures = 0;
  for (;;) {
    let polled: Awaited<ReturnType<typeof adapterPollJob>>;
    try {
      polled = await adapterPollJob(jobId, scope, timeout);
    } catch (error) {
      // An answer the box gave (a failed job, an unknown id) is final; only a
      // lost connection or a gateway without the box is waited out.
      const status = error instanceof AdapterError ? error.status : 0;
      const transient = status === 0 || status === 502 || status === 503 || status === 504;
      if (!transient || ++failures > FOLLOW_RETRIES) throw error;
      await new Promise((resolve) => setTimeout(resolve, FOLLOW_RETRY_MS));
      continue;
    }
    failures = 0;
    if (polled.answer) return polled.answer;
    if (polled.progress && onProgress) onProgress(polled.progress);
    timeout = pollTimeout(polled.progress);
  }
}

/** POST /api/v1/index/get/children — the box sync read (no identity, no ACL).
 *  Only the demo drive picker uses it, for the drive names under the root; the
 *  demo proxy refuses any other path. Folder browsing is adapterFolderChildren. */
export type MirrorEntry = {
  path: string;
  file: boolean;
  mtime: number | null;
  size: number | null;
};

export async function adapterChildren(path: string): Promise<MirrorEntry[]> {
  const res = await apiFetch(`${adapterUrl()}/api/v1/index/get/children`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path }),
    signal: AbortSignal.timeout(STATUS_TIMEOUT_MS),
  });
  if (!res.ok) throw new AdapterError(`index/get/children HTTP ${res.status}`, res.status);
  const j = (await safeJson(res)) as unknown;
  if (Array.isArray(j)) return j as MirrorEntry[];
  const legacy = (j as { children?: unknown }).children;
  return Array.isArray(legacy) ? (legacy as MirrorEntry[]) : [];
}

/**
 * Filename lookup under a drive, straight from the adapter's metadata mirror.
 * This is the `#search files:` quick action (spec F7 UX 2.A): deterministic, no
 * model involved, and over every drive in the request's scope unless `drives`
 * narrows it (the adapter refuses a drive outside the scope with 403). An empty
 * pattern lists everything, capped by the adapter's ADAPTER_FILE_SEARCH_LIMIT.
 */
export async function adapterDriveFiles(
  drive: string,
  pattern = "",
  drives?: string[],
): Promise<{ entries: MirrorEntry[]; truncated: boolean }> {
  const res = await apiFetch(`${adapterUrl()}/api/v1/ui/query`, {
    method: "POST",
    headers: vvsHeaders(drive, demoUser()),
    body: JSON.stringify({
      action: "search",
      mode: "files",
      query: `files:${pattern}`,
      ...(drives?.length ? { drives } : {}),
      ...purposeFields(),
    }),
    signal: AbortSignal.timeout(FILES_TIMEOUT_MS),
  });
  const j = await safeJson(res);
  if (!res.ok) {
    throw new AdapterError((j.error as string) ?? `ui/query HTTP ${res.status}`, res.status);
  }
  return {
    entries: Array.isArray(j.files) ? (j.files as MirrorEntry[]) : [],
    truncated: Boolean(j.truncated),
  };
}

/**
 * POST /api/v1/ui/files/children — one folder of the drive. The adapter applies
 * the caller's identity, drive scope and file/folder ACL (E03); a folder the
 * caller may not see answers 404 like a missing one.
 */
export async function adapterFolderChildren(drive: string, path: string): Promise<MirrorEntry[]> {
  const res = await apiFetch(`${adapterUrl()}/api/v1/ui/files/children`, {
    method: "POST",
    headers: vvsHeaders(drive, demoUser()),
    body: JSON.stringify({ path }),
    signal: AbortSignal.timeout(FILES_TIMEOUT_MS),
  });
  const j = await safeJson(res);
  if (!res.ok) {
    throw new AdapterError(
      (j.error as string) ?? `ui/files/children HTTP ${res.status}`,
      res.status,
    );
  }
  return Array.isArray(j.entries) ? (j.entries as MirrorEntry[]) : [];
}

/**
 * GET /api/v1/ui/insight — the system view of THIS caller: drive, file and
 * index counts over what the caller may see (E03). The box-wide counters of
 * /api/v1/status are only reported to the ViVeSecBox itself.
 */
export type AdapterInsight = {
  ok?: boolean;
  drives?: { path: string; name: string; files: number; folders: number; bytes: number }[];
  types?: { ext: string; files: number; bytes: number }[];
  files?: number;
  folders?: number;
  bytes?: number;
  truncated?: boolean;
  index?: { documents?: number; pages?: number; chunks?: number; skipped?: number } | null;
  generated_files?: number;
  storage_mode?: string;
  ws_fs?: { connected?: boolean };
  features?: string[];
  watchdog_seconds?: number;
  sessions?: { active?: number | null };
};

export async function adapterInsight(drive: string): Promise<AdapterInsight> {
  const res = await apiFetch(`${adapterUrl()}/api/v1/ui/insight`, {
    headers: vvsHeaders(drive, demoUser()),
    signal: AbortSignal.timeout(STATUS_TIMEOUT_MS),
  });
  const j = await safeJson(res);
  if (!res.ok) {
    throw new AdapterError((j.error as string) ?? `ui/insight HTTP ${res.status}`, res.status);
  }
  return j as AdapterInsight;
}

// ---------------------------------------------------------------------------
// E26 — relationship analysis. POST /api/v1/ui/graph/<endpoint>: the adapter
// adds the caller's scope and access itself; the body only carries the query.
// ---------------------------------------------------------------------------

const GRAPH_TIMEOUT_MS = 60_000;

export class AdapterGraphError extends Error {
  constructor(
    message: string,
    readonly status: number,
    /** E33: the profile field a refused profile is wrong at ("relation_types[3].label"). */
    readonly field?: string,
    /** AH12: what a refused source draft got wrong ("choose_person"), and its column. */
    readonly code?: string,
    readonly column?: string,
  ) {
    super(message);
    this.name = "AdapterGraphError";
  }
}

export async function adapterGraph<T>(
  endpoint:
    | "query"
    | "status"
    | "review/list"
    | "review/decide"
    | "review/history"
    | "review/undo"
    | "profile/get"
    | "profile/set"
    | "profile/template"
    | "profile/suggest"
    | "profile/suggest/apply"
    | "dossier"
    | "image/log"
    | "investigation/export"
    | "investigation/graph"
    | "investigation/summaries"
    | "reprocess/status"
    | "reprocess/start"
    | "reprocess/cancel"
    | "import"
    | "import/sources"
    | "import/inspect"
    | "import/learn"
    | "import/learn/apply"
    | "import/aliases/apply"
    | "import/status"
    | "import/rag"
    | "watch/list"
    | "watch/add"
    | "watch/remove"
    | "watch/check"
    | "watch/seen",
  body: Record<string, unknown>,
  drive: string,
  timeoutMs: number = GRAPH_TIMEOUT_MS,
): Promise<T> {
  const res = await apiFetch(`${adapterUrl()}/api/v1/ui/graph/${endpoint}`, {
    method: "POST",
    headers: vvsHeaders(drive, demoUser()),
    body: JSON.stringify({ ...body, ...purposeFields() }),
    signal: AbortSignal.timeout(timeoutMs),
  });
  const j = await safeJson(res);
  if (!res.ok) {
    throw new AdapterGraphError(
      (j.error as string) ?? `ui/graph/${endpoint} HTTP ${res.status}`,
      res.status,
      typeof j.field === "string" && j.field ? j.field : undefined,
      typeof j.code === "string" && j.code ? j.code : undefined,
      typeof j.column === "string" && j.column ? j.column : undefined,
    );
  }
  // A body cut off on the way (e.g. a dropped HTTP/2 connection) reads as {}:
  // that is a failed call, not an empty answer the views would try to draw.
  if (j.ok !== true) {
    throw new AdapterGraphError(`ui/graph/${endpoint}: incomplete answer`, 502);
  }
  return j as T;
}

/** E10b: documents of the caller's scope the search cannot read, with the reason. */
export type AdapterSkipped = {
  ok: boolean;
  count: number;
  reasons: Record<string, number>;
  pages_skipped: number;
  documents: {
    source_path: string;
    reason: string;
    ocr_state?: string;
    size?: number;
    skipped_pages?: { page: number; reason: string; quality: number | null }[];
    /** Standalone box: how far a reread of this stored file got. */
    reread?: { state: "queued" | "running" | "done" | "failed"; error?: string | null };
    /** Standalone box, store writer: the box holds the file (only then it can
     *  be read again; one indexed by an earlier sync can only be deleted). */
    stored?: boolean;
  }[];
  truncated: boolean;
  /** Standalone box, store writer: the files can be read again / deleted. */
  can_reread?: boolean;
  can_delete?: boolean;
  /** Rereads still queued or running. */
  rereading?: number;
};

/** Standalone box: read stored documents again (text, then OCR) -- the given
 *  paths, or every skipped document of one reason in the caller's scope. */
export async function adapterReread(
  drive: string,
  target: { paths: string[] } | { reason: string },
): Promise<{ queued: number; skipped: number; refused: number }> {
  const res = await apiFetch(`${adapterUrl()}/api/v1/ui/index/reread`, {
    method: "POST",
    headers: vvsHeaders(drive, demoUser()),
    body: JSON.stringify(target),
    signal: AbortSignal.timeout(GRAPH_TIMEOUT_MS),
  });
  const j = await safeJson(res);
  if (!res.ok) {
    throw new AdapterGraphError(
      (j.error as string) ?? `ui/index/reread HTTP ${res.status}`,
      res.status,
    );
  }
  return {
    queued: Number(j.queued) || 0,
    skipped: Number(j.skipped) || 0,
    refused: Number(j.refused) || 0,
  };
}

export async function adapterSkipped(drive: string): Promise<AdapterSkipped> {
  const res = await apiFetch(`${adapterUrl()}/api/v1/ui/index/skipped`, {
    method: "POST",
    headers: vvsHeaders(drive, demoUser()),
    body: "{}",
    signal: AbortSignal.timeout(GRAPH_TIMEOUT_MS),
  });
  const j = await safeJson(res);
  if (!res.ok) {
    throw new AdapterGraphError(
      (j.error as string) ?? `ui/index/skipped HTTP ${res.status}`,
      res.status,
    );
  }
  return j as AdapterSkipped;
}

/** One record of the query log (adapter/querylog.py) as its viewer may see it. */
export type AdapterQueryLogRecord = {
  ts: string;
  user: string;
  kind: string;
  drive?: string;
  drives?: string[];
  case_ref?: string | null;
  legal_basis?: string | null;
  question?: string;
  question_sha256: string;
  /** E29: a protected member's record, shown to this viewer without text and sources. */
  sealed?: boolean;
  hash?: string;
  intact: boolean;
  result?: {
    ok?: boolean;
    audit_id?: string | null;
    citations?: number;
    sources?: string[];
    hidden_sources?: number;
    graph_calls?: string[];
    error?: string | null;
    status?: number;
    records?: number;
  } | null;
};

/** The query log view: an analyst's own records, or everyone's for a leader. */
export type AdapterQueryLog = {
  ok: boolean;
  enabled: boolean;
  role: "analyst" | "leader";
  retention_days: number;
  keeps_text: boolean;
  from: string;
  to: string;
  /** Where this view ends ("YYYYMMDD:N"): pass it back as `before` for more pages. */
  as_of: string;
  total: number;
  records: AdapterQueryLogRecord[];
};

export async function adapterQueryLog(
  drive: string,
  filter: {
    from?: string;
    to?: string;
    user?: string;
    caseRef?: string;
    /** The whole number, not a part of it: every question and task of one case. */
    caseRefExact?: boolean;
    offset?: number;
    before?: string;
  },
): Promise<AdapterQueryLog> {
  const res = await apiFetch(`${adapterUrl()}/api/v1/ui/querylog`, {
    method: "POST",
    headers: vvsHeaders(drive, demoUser()),
    body: JSON.stringify({
      from: filter.from || undefined,
      to: filter.to || undefined,
      user: filter.user || undefined,
      case_ref: filter.caseRef || undefined,
      case_ref_exact: filter.caseRef && filter.caseRefExact ? true : undefined,
      offset: filter.offset || undefined,
      before: filter.before || undefined,
      limit: 50,
    }),
    signal: AbortSignal.timeout(GRAPH_TIMEOUT_MS),
  });
  const j = await safeJson(res);
  if (!res.ok) {
    throw new AdapterGraphError(
      (j.error as string) ?? `ui/querylog HTTP ${res.status}`,
      res.status,
    );
  }
  return j as AdapterQueryLog;
}

/* ---------- Case numbers (adapter casenum.py) ----------
   Every call is a POST with its choices in the JSON body: the tile's frame
   socket drops a GET's query string. */

async function caseCall<T>(endpoint: string, body: Record<string, unknown>): Promise<T> {
  const res = await apiFetch(`${adapterUrl()}/api/v1/ui/case-numbers/${endpoint}`, {
    method: "POST",
    headers: vvsHeaders(demoDrive(), demoUser()),
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(FILES_TIMEOUT_MS),
  });
  const j = await safeJson(res);
  if (!res.ok) {
    throw new AdapterError(
      (j.error as string) ?? `ui/case-numbers/${endpoint} HTTP ${res.status}`,
      res.status,
    );
  }
  return j as T;
}

export type AdapterCaseNext = {
  mode: "off" | "optional" | "required";
  asks_case_ref: boolean;
  case_numbering: boolean;
  /** The number a new case would get now; it is issued with the first send. */
  next: string | null;
  next_error: string | null;
  pattern: string | null;
  example: string | null;
};

/** The number a new case would get (nothing is taken). */
export const adapterCaseNext = () => caseCall<AdapterCaseNext>("next", {});

export type AdapterCase = {
  case_ref: string;
  issued: boolean;
  first_ts: number | null;
  last_ts: number | null;
  mine: boolean;
};

export type AdapterCaseList = {
  configured: boolean;
  scope: "own" | "all";
  cases: AdapterCase[];
  total: number;
};

/** The earlier case numbers the caller may continue, newest first; `q` is a part of one. */
export const adapterCaseList = (query: { q?: string; offset?: number; limit?: number } = {}) =>
  caseCall<AdapterCaseList>("list", {
    q: query.q || undefined,
    offset: query.offset || undefined,
    limit: query.limit || undefined,
  });

export type AdapterCaseValidation = {
  valid: boolean;
  /** case_ref_empty | case_ref_too_long | case_ref_control | case_ref_format */
  code: string | null;
  message: string | null;
  /** The number as the box reads it (whitespace collapsed). */
  case_ref: string;
  known: boolean;
  pattern: string | null;
  example: string | null;
};

/** Whether a typed case number has the form the box expects. */
export const adapterCaseValidate = (caseRef: string) =>
  caseCall<AdapterCaseValidation>("validate", { case_ref: caseRef });
// POST /api/v1/ui/save stores the generated file in the session store first,
// then transfers it to the ViVeSecBox drive over the ws-fs channel. When the
// transfer is rejected (permission) or no channel is up, the copy stays stored
// and is offered for download over the tunnel instead.
// ---------------------------------------------------------------------------

export type AdapterSaveInput = {
  name: string;
  text: string;
  /** Rendered by the adapter (docgen.py): md | txt | pdf | docx | pptx; xlsx (answer_xlsx.py). */
  format?: string;
  title?: string;
  drive?: string;
  user?: string;
  /** UI language (en | hu | da | de): the PDF footer and the DOCX spelling language. */
  lang?: string;
  /** "answer": a chat answer, whose opening courtesy line the adapter drops. */
  kind?: "answer";
  /** The answer's sources as its source cards show them: the document keeps
   *  the "[#n]" marks as "[n]" and lists these at its end. */
  sources?: SaveSource[];
  /** The case number to name the file by (default: the current case). */
  caseRef?: string;
};

export type SaveSource = {
  rank: number;
  /** The file name (or the profile's name) the source card shows. */
  label: string;
  /** Where the file is: its folder relative to the room. */
  where?: string;
  /** The page number, when the source has one. */
  page?: number;
};

export type AdapterSaveResult = {
  ok: boolean;
  transferred: boolean;
  name: string;
  /** Drive-relative path when the transfer succeeded. */
  path?: string;
  /** The format the adapter actually rendered. */
  format?: string;
  size?: number;
  /** Why the file stayed on the AIBox: permission | no-channel | ... */
  reason?: string;
  /** Adapter download endpoint (tunnel fallback) when stored. */
  download?: string;
  /** The drive the result went to (root, display name): the box decides. */
  drive?: string;
  drive_name?: string;
  error?: string;
};

const SAVE_TIMEOUT_MS = 45_000; // save waits for the ws put-file ack (+retries)

/** POST /api/v1/ui/save — session-store + ws-fs transfer of a generated file. */
export async function adapterSave(input: AdapterSaveInput): Promise<AdapterSaveResult> {
  const drive = input.drive ?? demoDrive();
  const user = input.user ?? demoUser();
  const res = await apiFetch(`${adapterUrl()}/api/v1/ui/save`, {
    method: "POST",
    headers: vvsHeaders(drive, user),
    body: JSON.stringify({
      name: input.name,
      text: input.text,
      format: input.format,
      title: input.title,
      lang: input.lang,
      kind: input.kind,
      sources: input.sources,
      // A numbering box prefixes the saved file's name with the case number.
      case_ref:
        input.caseRef ||
        (requestPurpose.caseMode === "existing" ? requestPurpose.caseRef : undefined) ||
        undefined,
    }),
    signal: AbortSignal.timeout(SAVE_TIMEOUT_MS),
  });
  const j = await safeJson(res);
  if (!res.ok) {
    throw new AdapterError((j.error as string) ?? `ui/save HTTP ${res.status}`, res.status);
  }
  return {
    ok: Boolean(j.ok),
    transferred: Boolean(j.transferred),
    name: (j.name as string) ?? input.name,
    path: j.path as string | undefined,
    format: j.format as string | undefined,
    size: typeof j.size === "number" ? j.size : undefined,
    reason: j.reason as string | undefined,
    download: j.download as string | undefined,
    drive: j.drive as string | undefined,
    drive_name: j.drive_name as string | undefined,
    error: j.error as string | undefined,
  };
}

/** POST /api/v1/ui/client-log — the frame channel's drops of the last page
 *  (frame-channel.ts) for the adapter's log. Best effort: false on any failure. */
export async function adapterClientLog(app: string, events: unknown[]): Promise<boolean> {
  try {
    const res = await apiFetch(`${adapterUrl()}/api/v1/ui/client-log`, {
      method: "POST",
      headers: vvsHeaders("", demoUser()),
      body: JSON.stringify({ kind: "frame-channel", app, events }),
      signal: AbortSignal.timeout(STATUS_TIMEOUT_MS),
    });
    return res.ok;
  } catch {
    return false;
  }
}

export type AdapterGeneratedFile = { name: string; size: number; mtime: number };

// ---------------------------------------------------------------------------
// Answer feedback — POST /api/v1/ui/feedback. The adapter joins the rating
// with the full answer trace (retrieved hits, citations, confidence) by the
// audit id and appends it to JSONL on the box; rated exchanges are the seed
// of a per-customer gold set. question/answer only travel as a fallback echo
// for when the box no longer holds the trace (restart).
// ---------------------------------------------------------------------------

export type AdapterFeedbackInput = {
  auditId: string;
  rating: "up" | "down";
  reason?: string;
  comment?: string;
  question?: string;
  answer?: string;
  drive?: string;
  user?: string;
};

export type AdapterFeedbackResult = {
  ok: boolean;
  /** JSONL file the record went into. */
  stored?: string;
  /** Whether the box still held the full answer trace. */
  trace?: boolean;
  error?: string;
};

/** POST /api/v1/ui/feedback — rate one generated answer (up/down). */
export async function adapterFeedback(input: AdapterFeedbackInput): Promise<AdapterFeedbackResult> {
  const drive = input.drive ?? demoDrive();
  const user = input.user ?? demoUser();
  const res = await apiFetch(`${adapterUrl()}/api/v1/ui/feedback`, {
    method: "POST",
    headers: vvsHeaders(drive, user),
    body: JSON.stringify({
      audit_id: input.auditId,
      rating: input.rating,
      reason: input.reason,
      comment: input.comment,
      question: input.question,
      answer: input.answer,
    }),
    signal: AbortSignal.timeout(STATUS_TIMEOUT_MS),
  });
  const j = await safeJson(res);
  if (!res.ok) {
    throw new AdapterError((j.error as string) ?? `ui/feedback HTTP ${res.status}`, res.status);
  }
  return {
    ok: Boolean(j.ok),
    stored: j.stored as string | undefined,
    trace: typeof j.trace === "boolean" ? j.trace : undefined,
    error: j.error as string | undefined,
  };
}

/** GET /api/v1/ui/files — what is still sitting in this session's store
 *  (i.e. everything the box has NOT taken over the ws-fs channel). */
export async function adapterGeneratedFiles(input?: {
  drive?: string;
  user?: string;
}): Promise<AdapterGeneratedFile[]> {
  const drive = input?.drive ?? demoDrive();
  const user = input?.user ?? demoUser();
  const res = await apiFetch(`${adapterUrl()}/api/v1/ui/files`, {
    headers: vvsHeaders(drive, user),
    signal: AbortSignal.timeout(STATUS_TIMEOUT_MS),
  });
  const j = await safeJson(res);
  if (!res.ok) {
    throw new AdapterError((j.error as string) ?? `ui/files HTTP ${res.status}`, res.status);
  }
  const files = Array.isArray(j.files) ? j.files : [];
  return files.map((f: Record<string, unknown>) => ({
    name: String(f.name ?? ""),
    size: typeof f.size === "number" ? f.size : 0,
    mtime: typeof f.mtime === "number" ? f.mtime : 0,
  }));
}

/** GET /api/v1/ui/files/download — fetch a session-stored generated file
 * (the tunnel download fallback). Returns the bytes base64-encoded so the
 * server function can hand them to the browser. */
export async function adapterDownloadGenerated(input: {
  name: string;
  drive?: string;
  user?: string;
}): Promise<{
  ok: boolean;
  name: string;
  contentB64?: string;
  contentType?: string;
  error?: string;
}> {
  const drive = input.drive ?? demoDrive();
  const user = input.user ?? demoUser();
  const qs = new URLSearchParams({ name: input.name }).toString();
  const res = await apiFetch(`${adapterUrl()}/api/v1/ui/files/download?${qs}`, {
    method: "GET",
    headers: vvsHeaders(drive, user),
    signal: AbortSignal.timeout(STATUS_TIMEOUT_MS),
  });
  if (!res.ok) {
    const j = await safeJson(res);
    return { ok: false, name: input.name, error: (j.error as string) ?? `HTTP ${res.status}` };
  }
  const buf = Buffer.from(await res.arrayBuffer());
  return {
    ok: true,
    name: input.name,
    contentB64: buf.toString("base64"),
    contentType: res.headers.get("content-type") ?? "application/octet-stream",
  };
}

/** How long the box may take to hand over a document (ws-fs round trip). */
const DRIVE_FILE_TIMEOUT_MS = 60_000;

/** POST /api/v1/ui/file — the ORIGINAL document, fetched from the ViVeSecBox.
 *
 * The AI Box only ever stored the passages it retrieved, so showing the real
 * document means asking the box for it. The adapter re-checks the read scope,
 * so a path outside this request's drives comes back as 403 rather than bytes.
 *
 * POST, not GET: embedded in the ViVeSecBox the tunnel drops the query string
 * of a GET, so `?path=` arrived empty (measured on the demo box: every embedded
 * call landed as a bare /ui/file -> 400). The path is sent BOTH in the body and
 * in the query, because which of the two their tunnel preserves is its own
 * implementation detail; the adapter reads the body first and falls back.
 */
export async function adapterDriveFile(input: {
  path: string;
  drive?: string;
  user?: string;
}): Promise<{ ok: boolean; blob?: Blob; contentType?: string; error?: string }> {
  const drive = input.drive ?? demoDrive();
  const user = input.user ?? demoUser();
  const encoded = isEmbedded();
  const payload = { path: input.path, ...(encoded ? { encode: "base64" } : {}) };
  const qs = new URLSearchParams(payload).toString();
  let res: Response;
  try {
    res = await apiFetch(`${adapterUrl()}/api/v1/ui/file?${qs}`, {
      method: "POST",
      headers: vvsHeaders(drive, user),
      body: JSON.stringify(payload),
      signal: AbortSignal.timeout(DRIVE_FILE_TIMEOUT_MS),
    });
  } catch (err) {
    return { ok: false, error: err instanceof Error ? err.message : "request failed" };
  }
  if (!res.ok) {
    const j = await safeJson(res);
    return { ok: false, error: (j.error as string) ?? `HTTP ${res.status}` };
  }
  if (encoded) {
    const document = await safeJson(res);
    if (document.ok !== true || typeof document.content_b64 !== "string") {
      return { ok: false, error: "Invalid encoded document response" };
    }
    try {
      const binary = atob(document.content_b64);
      const bytes = Uint8Array.from(binary, (character) => character.charCodeAt(0));
      const contentType =
        typeof document.content_type === "string"
          ? document.content_type
          : "application/octet-stream";
      return { ok: true, blob: new Blob([bytes], { type: contentType }), contentType };
    } catch {
      return { ok: false, error: "Invalid base64 document content" };
    }
  }
  return {
    ok: true,
    blob: await res.blob(),
    contentType: res.headers.get("content-type") ?? "application/octet-stream",
  };
}

export type DocumentPreviewTable = {
  name: string;
  header: (string | null)[];
  rows: unknown[][];
  /** The source's own row numbers (a spreadsheet's), one per row. */
  rowNumbers: number[];
  rowsTotal: number;
  truncated: boolean;
};

export type DocumentPreview = {
  ok: boolean;
  text?: string;
  tables?: DocumentPreviewTable[];
  truncated?: boolean;
  error?: string;
};

/** POST /api/v1/ui/file/preview — an office document (spreadsheet, Word,
 *  presentation) as its text and tables, read on the box under the same scope
 *  and ACL as /ui/file. A simplified view: the formatting is not kept. */
export async function adapterDriveFilePreview(input: {
  path: string;
  drive?: string;
  user?: string;
}): Promise<DocumentPreview> {
  const drive = input.drive ?? demoDrive();
  const user = input.user ?? demoUser();
  let res: Response;
  try {
    res = await apiFetch(`${adapterUrl()}/api/v1/ui/file/preview`, {
      method: "POST",
      headers: vvsHeaders(drive, user),
      body: JSON.stringify({ path: input.path }),
      signal: AbortSignal.timeout(DRIVE_FILE_TIMEOUT_MS),
    });
  } catch (err) {
    return { ok: false, error: err instanceof Error ? err.message : "request failed" };
  }
  const j = await safeJson(res);
  if (!res.ok || j.ok !== true) {
    return { ok: false, error: (j.error as string) ?? `HTTP ${res.status}` };
  }
  const tables = Array.isArray(j.tables) ? (j.tables as Record<string, unknown>[]) : [];
  return {
    ok: true,
    text: typeof j.text === "string" ? j.text : "",
    truncated: j.truncated === true,
    tables: tables.map((t) => ({
      name: typeof t.name === "string" ? t.name : "",
      header: Array.isArray(t.header) ? (t.header as (string | null)[]) : [],
      rows: Array.isArray(t.rows) ? (t.rows as unknown[][]) : [],
      rowNumbers: Array.isArray(t.row_numbers) ? (t.row_numbers as number[]) : [],
      rowsTotal: typeof t.rows_total === "number" ? t.rows_total : 0,
      truncated: t.truncated === true,
    })),
  };
}

// ---------------------------------------------------------------------------
// Standalone file store (E27 S5). The box keeps the originals itself: uploads
// are scanned in quarantine, then indexed on the box. Every call goes through
// the login gate, which adds the signed identity; the adapter checks the room,
// the ACL and whether the caller may write (ADAPTER_STORE_WRITERS).
// ---------------------------------------------------------------------------

export type StoreInfo = {
  writable: boolean;
  maxBytes: number;
  /** Lower-case extensions with the dot; null = any type. */
  extensions: string[] | null;
  scan: string;
  scanner: { ok: boolean } | null;
  rooms: string[];
  video: {
    maxBytes: number;
    maxSeconds: number;
    extensions: string[];
    transcript: boolean;
  } | null;
};

export type StoreEntry = {
  path: string;
  name: string;
  file: boolean;
  size: number | null;
  /** Milliseconds since the epoch; null for an entry only the index knows. */
  modified: number | null;
  /** The original is held on the box (downloadable). */
  stored: boolean;
  indexed: boolean;
  /** Saved by the box itself (AH6): never a source of the search or the graph. */
  own_output?: boolean;
};

export type StoreUploadStatus =
  | "queued"
  | "waiting_scanner"
  | "indexing"
  | "index_pending"
  | "indexed"
  | "stored"
  | "infected"
  | "rejected"
  | "failed"
  | "cancelled";

export type StoreUpload = {
  id: string;
  path: string;
  size: number;
  sha256: string;
  status: StoreUploadStatus;
  scan: string | null;
  signature: string | null;
  reason: string | null;
  chunks: number | null;
  created: number;
  updated: number;
};

export const STORE_FINAL_STATES: ReadonlySet<StoreUploadStatus> = new Set([
  "indexed",
  "stored",
  "infected",
  "rejected",
  "failed",
  "cancelled",
]);

export class StoreError extends Error {
  constructor(
    readonly code: string,
    readonly status: number,
  ) {
    super(code);
    this.name = "StoreError";
  }
}

const STORE_TIMEOUT_MS = 15_000;

async function storeCall(
  drive: string,
  endpoint: string,
  body?: Record<string, unknown>,
): Promise<Record<string, unknown>> {
  let res: Response;
  try {
    res = await apiFetch(`${adapterUrl()}/api/v1/ui/store/${endpoint}`, {
      method: body ? "POST" : "GET",
      headers: vvsHeaders(drive, demoUser()),
      body: body ? JSON.stringify(body) : undefined,
      signal: AbortSignal.timeout(STORE_TIMEOUT_MS),
    });
  } catch (reason) {
    throw new StoreError(isChannelDown(reason) ? "channel_lost" : "network", 0);
  }
  const j = await safeJson(res);
  if (!res.ok) throw new StoreError(String(j.error ?? `http_${res.status}`), res.status);
  return j;
}

/** What the store allows this caller; null when the box has no file store
 *  (a ViVeSecBox-integrated box, where the ViVeSecBox owns the files). The
 *  Matrix app keeps its files on the box, so it asks through its tunnel. */
export async function storeInfo(drive: string): Promise<StoreInfo | null> {
  if (isEmbedded() && !isMatrixEmbed()) return null;
  try {
    const j = await storeCall(drive, "info");
    const video =
      !isEmbedded() && j.video && typeof j.video === "object"
        ? (j.video as Record<string, unknown>)
        : null;
    return {
      writable: Boolean(j.writable),
      maxBytes: Number(j.max_bytes) || 0,
      extensions: Array.isArray(j.extensions) ? (j.extensions as string[]) : null,
      scan: String(j.scan ?? ""),
      scanner: (j.scanner as { ok: boolean } | null) ?? null,
      rooms: Array.isArray(j.rooms) ? (j.rooms as string[]) : [],
      video:
        video &&
        typeof video.max_bytes === "number" &&
        video.max_bytes > 0 &&
        typeof video.max_seconds === "number" &&
        video.max_seconds > 0 &&
        Array.isArray(video.extensions) &&
        video.extensions.every((ext) => typeof ext === "string")
          ? {
              maxBytes: video.max_bytes,
              maxSeconds: video.max_seconds,
              extensions: video.extensions,
              transcript: video.transcript === true,
            }
          : null,
    };
  } catch (err) {
    if (err instanceof StoreError && (err.status === 404 || err.status === 503)) return null;
    throw err;
  }
}

export async function storeList(
  drive: string,
  path: string,
): Promise<{ path: string; room: string; writable: boolean; entries: StoreEntry[] }> {
  const j = await storeCall(drive, "list", { path });
  return {
    path: String(j.path ?? path),
    room: String(j.room ?? ""),
    writable: Boolean(j.writable),
    entries: Array.isArray(j.entries) ? (j.entries as StoreEntry[]) : [],
  };
}

export async function storeUploads(drive: string): Promise<StoreUpload[]> {
  const j = await storeCall(drive, "uploads");
  return Array.isArray(j.uploads) ? (j.uploads as StoreUpload[]) : [];
}

export async function storeDismiss(drive: string, id: string): Promise<void> {
  await storeCall(drive, "uploads/dismiss", { id });
}

export async function storeMkdir(drive: string, path: string): Promise<void> {
  await storeCall(drive, "mkdir", { path });
}

export async function storeDelete(drive: string, path: string): Promise<void> {
  await storeCall(drive, "delete", { path });
}

/**
 * POST /api/v1/ui/store/upload — one file as the raw body. XMLHttpRequest
 * rather than fetch, for the upload progress. The target path travels in a
 * header (percent-encoded), so no file name ends up in an access log.
 * Embedded, the frame socket carries the bytes instead (no upload progress).
 */
export function storeUpload(input: {
  drive: string;
  path: string;
  file: Blob;
  overwrite?: boolean;
  onProgress?: (sent: number, total: number) => void;
  signal?: AbortSignal;
}): Promise<StoreUpload> {
  if (isEmbedded()) return storeUploadEmbedded(input);
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${adapterUrl()}/api/v1/ui/store/upload`);
    const headers = new Headers(withCsrf({ method: "POST" })?.headers);
    headers.set("Content-Type", "application/octet-stream");
    headers.set("X-Store-Path", encodeURIComponent(input.path));
    if (input.drive) headers.set("X-Demo-Drive", input.drive);
    if (input.overwrite) headers.set("X-Store-Overwrite", "1");
    headers.forEach((value, name) => xhr.setRequestHeader(name, value));
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) input.onProgress?.(event.loaded, event.total);
    };
    xhr.onload = () => {
      const signal = xhr.getResponseHeader(AUTH_SIGNAL_HEADER);
      if (signal) {
        followAuthSignal(
          new Response(null, { status: xhr.status, headers: { [AUTH_SIGNAL_HEADER]: signal } }),
        );
      }
      let j: Record<string, unknown> = {};
      try {
        j = JSON.parse(xhr.responseText) as Record<string, unknown>;
      } catch {
        j = {};
      }
      if (xhr.status === 202 && j.upload) resolve(j.upload as StoreUpload);
      else reject(new StoreError(String(j.error ?? `http_${xhr.status}`), xhr.status));
    };
    xhr.onerror = () => reject(new StoreError("network", 0));
    xhr.onabort = () => reject(new StoreError("aborted", 0));
    input.signal?.addEventListener("abort", () => xhr.abort());
    xhr.send(input.file);
  });
}

/** The tile relays only Content-Type and Accept, and not every frame socket
 *  carries a binary body: the file goes as base64 in a JSON body, with the
 *  path and the overwrite choice beside it. */
async function storeUploadEmbedded(input: {
  drive: string;
  path: string;
  file: Blob;
  overwrite?: boolean;
  onProgress?: (sent: number, total: number) => void;
  signal?: AbortSignal;
}): Promise<StoreUpload> {
  const total = input.file.size;
  input.onProgress?.(0, total);
  let res: Response;
  try {
    res = await apiFetch(`${adapterUrl()}/api/v1/ui/store/upload`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        path: input.path,
        overwrite: Boolean(input.overwrite),
        content_b64: bytesToBase64(new Uint8Array(await input.file.arrayBuffer())),
      }),
      signal: input.signal,
    });
  } catch (reason) {
    throw new StoreError(
      input.signal?.aborted ? "aborted" : isChannelDown(reason) ? "channel_lost" : "network",
      0,
    );
  }
  const j = await safeJson(res);
  if (res.status === 202 && j.upload) {
    input.onProgress?.(total, total);
    return j.upload as StoreUpload;
  }
  throw new StoreError(String(j.error ?? `http_${res.status}`), res.status);
}

// ---------------------------------------------------------------------------
// Voice I/O. Speech is only an input and an output shell around the SAME
// grounded pipeline: /ui/stt returns text that is then sent through /ui/ask
// exactly as if it had been typed, and /ui/tts reads back an answer that was
// already produced, cited and scored. Nothing about retrieval changes.
// ---------------------------------------------------------------------------
const STT_TIMEOUT_MS = 120_000;
const TTS_TIMEOUT_MS = 120_000;

function bytesToBase64(bytes: Uint8Array): string {
  let binary = "";
  // Chunked: String.fromCharCode(...bigArray) blows the argument limit.
  const step = 0x8000;
  for (let i = 0; i < bytes.length; i += step) {
    binary += String.fromCharCode(...bytes.subarray(i, i + step));
  }
  return btoa(binary);
}

export type AdapterTranscript = { ok: boolean; text: string; error?: string };

/** POST /api/v1/ui/stt — recorded utterance -> text, transcribed on the box. */
export async function adapterTranscribe(input: {
  audio: Blob;
  lang?: string;
  drive?: string;
  user?: string;
}): Promise<AdapterTranscript> {
  const drive = input.drive ?? demoDrive();
  const user = input.user ?? demoUser();
  const bytes = new Uint8Array(await input.audio.arrayBuffer());
  try {
    const res = await apiFetch(`${adapterUrl()}/api/v1/ui/stt`, {
      method: "POST",
      headers: vvsHeaders(drive, user),
      body: JSON.stringify({
        audio_b64: bytesToBase64(bytes),
        content_type: input.audio.type || "audio/webm",
        lang: input.lang,
      }),
      signal: AbortSignal.timeout(STT_TIMEOUT_MS),
    });
    const j = await safeJson(res);
    if (!res.ok) {
      return { ok: false, text: "", error: (j.error as string) ?? `stt HTTP ${res.status}` };
    }
    return { ok: true, text: String(j.text ?? "").trim() };
  } catch (err) {
    return { ok: false, text: "", error: err instanceof Error ? err.message : "stt failed" };
  }
}

export type AdapterSpeech = { ok: boolean; audio?: Blob; truncated?: boolean; error?: string };

/** POST /api/v1/ui/tts — answer text -> spoken audio, synthesised on the box. */
export async function adapterSpeak(input: {
  text: string;
  lang?: string;
  drive?: string;
  user?: string;
}): Promise<AdapterSpeech> {
  const drive = input.drive ?? demoDrive();
  const user = input.user ?? demoUser();
  try {
    const res = await apiFetch(`${adapterUrl()}/api/v1/ui/tts`, {
      method: "POST",
      headers: vvsHeaders(drive, user),
      body: JSON.stringify({ text: input.text, lang: input.lang }),
      signal: AbortSignal.timeout(TTS_TIMEOUT_MS),
    });
    if (!res.ok) {
      const j = await safeJson(res);
      return { ok: false, error: (j.error as string) ?? `tts HTTP ${res.status}` };
    }
    return {
      ok: true,
      audio: await res.blob(),
      truncated: res.headers.get("X-Speech-Truncated") === "1",
    };
  } catch (err) {
    return { ok: false, error: err instanceof Error ? err.message : "tts failed" };
  }
}

// ---------------------------------------------------------------------------
// E30 office agent: a task on a named work pack (A8) and the proposal of one
// from a chat message (A8b). The box decides the scope and refuses with a code
// (`error`) and a message; the client only shows what the box lists.
// ---------------------------------------------------------------------------

export type OfficeTaskParam = { name: string; value: string; quote?: string };

export type OfficeProposalGroup = { folder: string; whole: boolean; files: string[] };

/** R-K3: what one run of a task would read of a selection (office_batch.coverage). */
export type OfficeCoverage = {
  files: number;
  maxFiles: number;
  over: boolean;
  batchable: boolean;
  batches: number;
  maxBatches: number;
  fits: boolean;
  /** A question about the files themselves: the inventory, no file limit. */
  inventory: boolean;
  types: { ext: string; files: number }[];
  subfolders: { folder: string; files: number }[];
};

/** R-K3: how a selection over the file limit runs, and the file types it keeps. */
export type OfficeRunChoice = { run?: "batches" | "first"; types?: string[] };

export type OfficeProposal = {
  proposalId: string;
  conversationId: string | null;
  query: string;
  items: string[];
  folders: string[];
  files: string[];
  groups: OfficeProposalGroup[];
  /** W1: files just below the proposed ones: shown unselected, the user may add them. */
  doubtful: string[];
  leftOut: number;
  maxFiles: number | null;
  coverage: OfficeCoverage | null;
  keywords: string[];
  searched: string[];
  params: OfficeTaskParam[];
  expires: number | null;
};

export type OfficeTaskStep = { name?: string; title?: string; status?: string };

/** E32: the sample of a task: a file of the caller's drives, or a library template. */
export type TaskSample = { path: string } | { library: string };
/** E32 S4: the file a request without a sample suggests (the user confirms it). */
export type SuggestedSample = { path: string; by: "name" | "folder" | "extension" | string };
/** E32 S4: a notice of the filled sample: a stable `code` and the fields it names. */
export type TemplateNotice = { code: string; [field: string]: unknown };
/** E32 S4: the filled sample of a finished task (sample_fill.view). */
export type OfficeTemplateResult = {
  format: string;
  status: "filled" | "fallback";
  sample: {
    source: string;
    path?: string;
    id?: string;
    name: string;
    sha256?: string;
    size?: number;
  } | null;
  notices: TemplateNotice[];
  controls: { name?: string; status?: string; [field: string]: unknown }[];
  summary: Record<string, unknown>;
};
/** E32 S2: a library template the caller may choose as a sample. */
export type LibraryTemplate = {
  id: string;
  name: string;
  format: string;
  template: boolean;
  size: number | null;
  uploadedAt: number | null;
  notices: TemplateNotice[];
  summary: Record<string, unknown>;
  defaultMaster: boolean;
};
export type OfficeTaskQuestion = {
  name: string;
  question?: string;
  options: string[];
  default?: unknown;
  why?: string;
  status?: string;
};
export type OfficeTaskSave = {
  at?: number;
  by?: string;
  format?: string;
  sha256?: string;
  name?: string | null;
  path?: string | null;
  transferred?: boolean;
  reason?: string | null;
  /** The drive the result went to (root, display name), decided by the box. */
  drive?: string | null;
  drive_name?: string | null;
  /** E32: "template" (the filled sample) or "report" (the own report). */
  output?: string;
};

/** The box's view of one task job (office_task.view). The draft is passed on
 *  as it came: its shape belongs to the report module and is read defensively. */
export type OfficeTaskView = {
  jobId: string;
  status: AdapterJobStatus;
  taskStatus: string | null;
  query: string;
  items: string[];
  params: Record<string, unknown>;
  continues: string | null;
  answeredBy: string | null;
  /** R-M13: the title of the task a refinement refines; the answered rounds so far,
   *  the rounds after which it stopped asking (null: it did not), the files added
   *  with the answers. */
  title: string | null;
  questionRound: number;
  questionLimit: number | null;
  addedItems: string[];
  /** R-M9: the task this one refines, and the task that refined this one. */
  refines: string | null;
  refinedBy: string | null;
  /** R-M7: the earlier task whose result this one read, and the conversation's first request. */
  follows: string | null;
  rootQuery: string | null;
  withContext: boolean;
  created: number | null;
  started: number | null;
  finished: number | null;
  error: string | null;
  message: string | null;
  progressPhase: string | null;
  progressDone: number;
  progressTotal: number;
  /** R-K3: the batch running now and their number (0: not batched); the run choice. */
  batch: number;
  batches: number;
  run: string | null;
  types: string[];
  selectedFiles: number | null;
  steps: OfficeTaskStep[];
  cancelRequested: boolean;
  queuePosition: number | null;
  estimate: AdapterTaskEstimate | null;
  questions: OfficeTaskQuestion[];
  text: string | null;
  draft: Record<string, unknown> | null;
  /** The files the task read and the ones it skipped (workpack.as_dict). */
  pack: {
    files: {
      path: string;
      status?: string;
      reason?: string | null;
      /** O3: ocr_pending, scanned or image; the UI words it. */
      reason_code?: string;
      rows?: number;
    }[];
    skipped: { path: string; reason?: string }[];
  } | null;
  /** F2: `schedule_id` when a scheduled run saved its complete result without a person. */
  approved: { by?: string; at?: number; schedule_id?: string } | null;
  saves: OfficeTaskSave[];
  /** E32: the sample, whether the own report is wanted next to it, the box's
   *  suggestion when none was named, the filled sample and what can be saved. */
  sample: TaskSample | null;
  withReport: boolean;
  suggestedSample: SuggestedSample | null;
  template: OfficeTemplateResult | null;
  outputs: ("template" | "report")[];
  /** F2: the schedule a run belongs to, and how it ended (saved, skipped…). */
  scheduleId: string | null;
  schedule: OfficeScheduleRun | null;
  /** The box can draw a deck's slides before it is saved (the deck renderer is on). */
  deckPreview: boolean;
};

/** F2 (R-M12): how one scheduled run ended (the job list's and the panel's `schedule`). */
export type OfficeScheduleRun = {
  schedule_id?: string;
  due?: number | null;
  /** saved | stored | partial | question | failed | not_saved | skipped */
  outcome?: string;
  reason?: string | null;
  path?: string | null;
  late?: boolean;
  finished?: number;
  count?: number;
  /** A result stored because the file channel was down: sent to the drive again
   *  when it is back (`gave_up` set when the box stopped trying). */
  redeliver?: {
    stored?: string;
    target?: string;
    attempts?: number;
    gave_up?: string;
    saved_at?: number;
  } | null;
};

/** A day of a month: 1..31, or the last one. */
export type ScheduleDay = number | "last";

export type ScheduleEnd =
  | { type: "never" }
  | { type: "until"; date: string }
  | { type: "count"; count: number };

/** The box's rule of a schedule (adapter/README.md, "Schedule rules"). A frequency
 *  takes the fields of its row; a rule stored before a field existed has none of
 *  `holiday`/`end` and reads and runs as before. */
export type OfficeScheduleRule = {
  freq: "once" | "daily" | "weekly" | "monthly" | "quarterly" | "yearly" | "custom" | "dates";
  /** HH:MM, the time the result must be ready, in the box's time zone. */
  time: string;
  /** once: the date. */
  date?: string;
  weekdays_only?: boolean;
  /** 0 = Monday … 6 = Sunday. */
  days?: number[];
  /** monthly, yearly and quarterly (with `month`): the day. */
  day?: ScheduleDay;
  /** monthly: the N-th `weekday` of the month ("first Monday", "last Friday"). */
  nth?: number | "last";
  weekday?: number;
  /** monthly and quarterly: the first or last working day. */
  workday?: "first" | "last";
  /** quarterly: the N-th day of the quarter. */
  day_of_quarter?: ScheduleDay;
  /** quarterly: the 1st..3rd month of the quarter; yearly: the month 1..12. */
  month?: number;
  /** custom: every N units from `start`. */
  every?: number;
  unit?: "day" | "week" | "month" | "quarter";
  start?: string;
  /** dates: a list of dates. */
  dates?: string[];
  /** What to do on a rest day (default: run on it). */
  holiday?: "none" | "previous" | "next" | "skip";
  end?: ScheduleEnd;
};

export type OfficeSchedule = {
  scheduleId: string;
  title: string;
  query: string;
  items: string[];
  recurrence: OfficeScheduleRule;
  /** awaiting_approval: asked with a proposal, on when its first result is approved. */
  state: "active" | "paused" | "awaiting_approval";
  pausedReason: string | null;
  nextDue: number | null;
  nextDueLocal: string | null;
  nextStartLocal: string | null;
  timezone: string;
  output: string | null;
  format: string | null;
  target: string | null;
  jobId: string | null;
  last: (OfficeScheduleRun & { job_id?: string; at?: number }) | null;
  pendingJob: string | null;
  retryReason: string | null;
  /** "matrix": a task of the Matrix's list; "office": an office task. */
  kind: "matrix" | "office";
  folder: string;
  nameTemplate: string;
  notify: ScheduleNotify[];
  caseRun: "same" | "new" | null;
  caseRef: string | null;
  /** Set when an administrator paused it (only an administrator resumes it). */
  pausedBy: string | null;
};

/** Which outcomes of a run raise the task list's "new" mark. */
export type ScheduleNotify = "done" | "partial" | "failed";

/** The output of a schedule besides its target: a folder under it, a file name
 *  template, the outcomes notified and the case number of each run. */
export type ScheduleExtras = {
  folder?: string;
  nameTemplate?: string;
  notify?: ScheduleNotify[];
  caseRun?: "same" | "new" | null;
};

function extrasBody(extras: ScheduleExtras): Record<string, unknown> {
  const body: Record<string, unknown> = {};
  if (extras.folder !== undefined) body.folder = extras.folder;
  if (extras.nameTemplate !== undefined) body.name_template = extras.nameTemplate;
  if (extras.notify !== undefined) body.notify = extras.notify;
  if (extras.caseRun !== undefined) body.case_run = extras.caseRun;
  return body;
}

export type OfficeScheduleList = {
  /** false: the caller cannot schedule here ("off" or "web_account"). */
  supported: boolean;
  reason: string | null;
  timezone: string;
  schedules: OfficeSchedule[];
  /** "matrix" in the Matrix AI: its tasks are scheduled, their answer saved to a room. */
  kind: "matrix" | "office";
  /** The case-number rules this app offers ([] without case numbers). */
  caseRuns: ("same" | "new")[];
};

/** F2: one run of a rule's preview: the day it takes place on, and the day the rule
 *  selected when a rest day moved it. */
export type OfficeSchedulePreviewRun = {
  /** YYYY-MM-DD HH:MM in the box's zone. */
  local: string;
  date: string;
  weekday: number;
  movedFrom: string | null;
};

/** F2: what a schedule's next run asks (its periods moved) and when it runs. */
export type OfficeSchedulePreview = {
  query: string;
  /** [before, after] of each moved period, e.g. ["2026-W48", "2026-W50"]. */
  shifts: [string, string][];
  nextDueLocal: string | null;
  nextStartLocal: string | null;
  runDate: string;
  timezone: string;
  /** The first run's file name by the template asked for (none: the box's own). */
  namePreview: string | null;
  /** The next five runs of the rule (fewer when its end leaves fewer). */
  runs: OfficeSchedulePreviewRun[];
};

/** F2: a schedule asked with a proposal's start, or changed in the list. */
export type OfficeScheduleChoice = ScheduleExtras & {
  recurrence: OfficeScheduleRule;
  output?: "template" | "report";
  format?: string;
  target?: string;
};

export type OfficeTaskSubmission = AdapterJobSubmission & {
  files: number;
  skipped: number;
  proposalId?: string;
  sample?: TaskSample | null;
  suggestedSample?: SuggestedSample | null;
  /** F2: the schedule kept until the first result is approved ("Run and schedule"). */
  schedule?: OfficeSchedule | null;
  scheduleError?: string | null;
};

export type OfficeSaveResult = {
  ok: boolean;
  transferred: boolean;
  name: string;
  format: string;
  size: number | null;
  path?: string;
  reason?: string;
  download?: string;
  stored?: boolean;
  sha256?: string;
  drive?: string;
  drive_name?: string;
  /** E32: which output was saved: the filled sample or the own report. */
  output?: string;
};

type Scope = Pick<AdapterAskInput, "drive" | "user">;

const str = (v: unknown) => (typeof v === "string" ? v : "");
const strOrNull = (v: unknown) => (typeof v === "string" && v ? v : null);
const numOrNull = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : null);

function parseEstimate(v: unknown): AdapterTaskEstimate | null {
  if (!v || typeof v !== "object") return null;
  const e = v as Record<string, unknown>;
  const low = numOrNull(e.low);
  const high = numOrNull(e.high);
  if (e.known === true && low !== null && high !== null) {
    return { known: true, low, high, basis: str(e.basis) };
  }
  return e.known === false ? { known: false, reason: str(e.reason) } : null;
}
const strList = (v: unknown) => (Array.isArray(v) ? v.filter((x) => typeof x === "string") : []);
const objList = <T>(v: unknown) =>
  (Array.isArray(v) ? v.filter((x) => x && typeof x === "object") : []) as T[];

function readCoverage(raw: unknown): OfficeCoverage | null {
  if (!raw || typeof raw !== "object") return null;
  const v = raw as Record<string, unknown>;
  const files = numOrNull(v.files);
  const maxFiles = numOrNull(v.max_files);
  if (files === null || maxFiles === null) return null;
  return {
    files,
    maxFiles,
    over: v.over === true,
    batchable: v.batchable === true,
    batches: numOrNull(v.batches) ?? 0,
    maxBatches: numOrNull(v.max_batches) ?? 1,
    fits: v.fits === true,
    inventory: v.inventory === true,
    types: objList<Record<string, unknown>>(v.types)
      .filter((t) => typeof t.ext === "string")
      .map((t) => ({ ext: str(t.ext), files: numOrNull(t.files) ?? 0 })),
    subfolders: objList<Record<string, unknown>>(v.subfolders)
      .filter((s) => typeof s.folder === "string")
      .map((s) => ({ folder: str(s.folder), files: numOrNull(s.files) ?? 0 })),
  };
}

function readProposal(raw: unknown): OfficeProposal | null {
  if (!raw || typeof raw !== "object") return null;
  const v = raw as Record<string, unknown>;
  const proposalId = str(v.proposal_id);
  if (!proposalId) return null;
  return {
    proposalId,
    conversationId: strOrNull(v.conversation_id),
    query: str(v.query),
    items: strList(v.items),
    folders: strList(v.folders),
    files: strList(v.files),
    groups: objList<Record<string, unknown>>(v.groups).map((g) => ({
      folder: str(g.folder),
      whole: g.whole === true,
      files: strList(g.files),
    })),
    doubtful: strList(v.doubtful),
    leftOut: typeof v.left_out === "number" ? v.left_out : 0,
    maxFiles: numOrNull(v.max_files),
    coverage: readCoverage(v.coverage),
    keywords: strList(v.keywords),
    searched: strList(v.searched),
    params: objList<Record<string, unknown>>(v.params)
      .filter((p) => typeof p.name === "string" && typeof p.value === "string")
      .map((p) => ({ name: str(p.name), value: str(p.value), quote: str(p.quote) || undefined })),
    expires: numOrNull(v.expires),
  };
}

function readSample(raw: unknown): TaskSample | null {
  if (!raw || typeof raw !== "object") return null;
  const v = raw as Record<string, unknown>;
  if (typeof v.library === "string" && v.library) return { library: v.library };
  if (typeof v.path === "string" && v.path) return { path: v.path };
  return null;
}

function readSuggested(raw: unknown): SuggestedSample | null {
  if (!raw || typeof raw !== "object") return null;
  const v = raw as Record<string, unknown>;
  return typeof v.path === "string" && v.path ? { path: v.path, by: str(v.by) } : null;
}

function readNotices(raw: unknown): TemplateNotice[] {
  return objList<Record<string, unknown>>(raw)
    .filter((n) => typeof n.code === "string" && n.code)
    .map((n) => n as TemplateNotice);
}

function readTemplateResult(raw: unknown): OfficeTemplateResult | null {
  if (!raw || typeof raw !== "object") return null;
  const v = raw as Record<string, unknown>;
  const sample =
    v.sample && typeof v.sample === "object" ? (v.sample as Record<string, unknown>) : null;
  return {
    format: str(v.format),
    status: v.status === "filled" ? "filled" : "fallback",
    sample: sample
      ? {
          source: str(sample.source),
          path: strOrNull(sample.path) ?? undefined,
          id: strOrNull(sample.id) ?? undefined,
          name: str(sample.name),
          sha256: strOrNull(sample.sha256) ?? undefined,
          size: numOrNull(sample.size) ?? undefined,
        }
      : null,
    notices: readNotices(v.notices),
    controls: objList(v.controls),
    summary:
      v.summary && typeof v.summary === "object" ? (v.summary as Record<string, unknown>) : {},
  };
}

function readTaskView(v: Record<string, unknown>): OfficeTaskView {
  return {
    jobId: str(v.job_id),
    status: (str(v.status) || "queued") as AdapterJobStatus,
    taskStatus: strOrNull(v.task_status),
    query: str(v.query),
    items: strList(v.items),
    params: v.params && typeof v.params === "object" ? (v.params as Record<string, unknown>) : {},
    continues: strOrNull(v.continues),
    answeredBy: strOrNull(v.answered_by),
    title: strOrNull(v.title),
    questionRound: numOrNull(v.question_round) ?? 0,
    questionLimit: numOrNull(v.question_limit) || null,
    addedItems: strList(v.added_items),
    refines: strOrNull(v.refines),
    refinedBy: strOrNull(v.refined_by),
    follows: strOrNull(v.follows),
    rootQuery: strOrNull(v.root_query),
    withContext: v.with_context === true,
    created: numOrNull(v.created),
    started: numOrNull(v.started),
    finished: numOrNull(v.finished),
    error: strOrNull(v.error),
    message: strOrNull(v.message),
    progressPhase: strOrNull(v.progress_phase),
    progressDone: numOrNull(v.progress_done) ?? 0,
    progressTotal: numOrNull(v.progress_total) ?? 0,
    batch: numOrNull(v.batch) ?? 0,
    batches: numOrNull(v.batches) ?? 0,
    run: strOrNull(v.run),
    types: strList(v.types),
    selectedFiles: numOrNull(v.selected_files),
    steps: objList<OfficeTaskStep>(v.steps),
    cancelRequested: v.cancel_requested === true,
    queuePosition: numOrNull(v.queue_position),
    estimate: parseEstimate(v.estimate),
    questions: objList<Record<string, unknown>>(v.questions)
      .filter((q) => typeof q.name === "string" && q.name)
      .map((q) => ({
        name: str(q.name),
        question: str(q.question) || undefined,
        options: strList(q.options),
        default: q.default,
        why: str(q.why) || undefined,
        status: str(q.status) || undefined,
      })),
    text: strOrNull(v.text),
    draft: v.draft && typeof v.draft === "object" ? (v.draft as Record<string, unknown>) : null,
    pack:
      v.pack && typeof v.pack === "object"
        ? {
            files: objList<{ path: string }>((v.pack as Record<string, unknown>).files),
            skipped: objList<{ path: string }>((v.pack as Record<string, unknown>).skipped),
          }
        : null,
    approved:
      v.approved && typeof v.approved === "object"
        ? (v.approved as { by?: string; at?: number; schedule_id?: string })
        : null,
    saves: objList<OfficeTaskSave>(v.saves),
    sample: readSample(v.sample),
    withReport: v.with_report === true,
    suggestedSample: readSuggested(v.suggested_sample),
    template: readTemplateResult(v.template),
    outputs: strList(v.outputs).filter(
      (o): o is "template" | "report" => o === "template" || o === "report",
    ),
    scheduleId: strOrNull(v.schedule_id),
    schedule:
      v.schedule && typeof v.schedule === "object" ? (v.schedule as OfficeScheduleRun) : null,
    deckPreview: v.deck_preview === true,
  };
}

function readSchedule(v: Record<string, unknown>): OfficeSchedule {
  const rule = (
    v.recurrence && typeof v.recurrence === "object" ? v.recurrence : {}
  ) as OfficeScheduleRule;
  return {
    scheduleId: str(v.schedule_id),
    title: str(v.title) || str(v.query),
    query: str(v.query),
    items: strList(v.items),
    recurrence: rule,
    state:
      v.state === "paused" || v.state === "awaiting_approval"
        ? (v.state as OfficeSchedule["state"])
        : "active",
    pausedReason: strOrNull(v.paused_reason),
    nextDue: numOrNull(v.next_due),
    nextDueLocal: strOrNull(v.next_due_local),
    nextStartLocal: strOrNull(v.next_start_local),
    timezone: str(v.timezone) || "UTC",
    output: strOrNull(v.output),
    format: strOrNull(v.format),
    target: strOrNull(v.target),
    jobId: strOrNull(v.job_id),
    last:
      v.last && typeof v.last === "object"
        ? (v.last as OfficeScheduleRun & { job_id?: string; at?: number })
        : null,
    pendingJob: strOrNull(v.pending_job),
    retryReason: strOrNull(v.retry_reason),
    kind: v.kind === "matrix" ? "matrix" : "office",
    folder: str(v.folder),
    nameTemplate: str(v.name_template),
    notify: strList(v.notify).filter(
      (n): n is ScheduleNotify => n === "done" || n === "partial" || n === "failed",
    ),
    caseRun: v.case_run === "same" || v.case_run === "new" ? v.case_run : null,
    caseRef: strOrNull(v.case_ref),
    pausedBy: strOrNull(v.paused_by),
  };
}

/** F2: schedule an approved task (ViVeSecBox users; the box refuses a web account). */
export async function adapterScheduleCreate(
  input: Scope &
    ScheduleExtras & {
      jobId: string;
      recurrence: OfficeScheduleRule;
      output?: "template" | "report";
      format?: string;
      target?: string;
    },
): Promise<OfficeSchedule> {
  const { body } = await officeCall(
    "task/schedule/create",
    {
      job_id: input.jobId,
      recurrence: input.recurrence,
      output: input.output,
      format: input.format,
      target: input.target,
      ...extrasBody(input),
      ...purposeFields(),
    },
    input,
  );
  return readSchedule((body.schedule ?? {}) as Record<string, unknown>);
}

export async function adapterScheduleList(scope: Scope = {}): Promise<OfficeScheduleList> {
  const { body } = await officeCall("task/schedule/list", {}, scope);
  return {
    supported: body.supported === true,
    reason: strOrNull(body.reason),
    timezone: str(body.timezone) || "UTC",
    schedules: objList<Record<string, unknown>>(body.schedules).map(readSchedule),
    kind: body.kind === "matrix" ? "matrix" : "office",
    caseRuns: strList(body.case_runs).filter(
      (r): r is "same" | "new" => r === "same" || r === "new",
    ),
  };
}

export async function adapterScheduleUpdate(
  scheduleId: string,
  state: "active" | "paused",
  scope: Scope = {},
): Promise<OfficeSchedule> {
  const { body } = await officeCall(
    "task/schedule/update",
    { schedule_id: scheduleId, state },
    scope,
  );
  return readSchedule((body.schedule ?? {}) as Record<string, unknown>);
}

export async function adapterScheduleDelete(scheduleId: string, scope: Scope = {}) {
  await officeCall("task/schedule/delete", { schedule_id: scheduleId }, scope);
}

/** F2: change a schedule's rule, output or target (a drive the caller is granted). */
export async function adapterScheduleChange(
  scheduleId: string,
  changes: Partial<OfficeScheduleChoice>,
  scope: Scope = {},
): Promise<OfficeSchedule> {
  const { body } = await officeCall(
    "task/schedule/update",
    {
      schedule_id: scheduleId,
      recurrence: changes.recurrence,
      output: changes.output,
      format: changes.format,
      target: changes.target,
      ...extrasBody(changes),
    },
    scope,
  );
  return readSchedule((body.schedule ?? {}) as Record<string, unknown>);
}

/** F2: run a schedule now, by the rules of a run on time; its next deadline stays. */
export async function adapterScheduleRun(
  scheduleId: string,
  scope: Scope = {},
): Promise<{ jobId: string; schedule: OfficeSchedule }> {
  const { body } = await officeCall("task/schedule/run", { schedule_id: scheduleId }, scope);
  return {
    jobId: str(body.job_id),
    schedule: readSchedule((body.schedule ?? {}) as Record<string, unknown>),
  };
}

/** F2: the next run's request of a task, a schedule or a proposal, by `recurrence`. */
export async function adapterSchedulePreview(
  input: Scope & {
    jobId?: string;
    scheduleId?: string;
    proposalId?: string;
    recurrence?: OfficeScheduleRule;
    nameTemplate?: string;
    format?: string;
  },
): Promise<OfficeSchedulePreview> {
  const { body } = await officeCall(
    "task/schedule/preview",
    {
      job_id: input.jobId,
      schedule_id: input.scheduleId,
      proposal_id: input.proposalId,
      recurrence: input.recurrence,
      name_template: input.nameTemplate || undefined,
      format: input.nameTemplate ? input.format : undefined,
    },
    input,
  );
  return {
    query: str(body.query),
    shifts: (Array.isArray(body.shifts) ? body.shifts : [])
      .filter((p): p is unknown[] => Array.isArray(p) && p.length === 2)
      .map((p) => [String(p[0]), String(p[1])] as [string, string]),
    nextDueLocal: strOrNull(body.next_due_local),
    nextStartLocal: strOrNull(body.next_start_local),
    runDate: str(body.run_date),
    timezone: str(body.timezone) || "UTC",
    namePreview: strOrNull(body.name_preview),
    runs: objList<Record<string, unknown>>(body.runs).map((run) => ({
      local: str(run.local),
      date: str(run.date),
      weekday: typeof run.weekday === "number" ? run.weekday : 0,
      movedFrom: strOrNull(run.moved_from),
    })),
  };
}

/** One office-agent call: POST with the VVS scope; a refusal throws an
 *  AdapterError carrying the box's code, message and named paths. */
async function officeCall(
  path: string,
  body: Record<string, unknown>,
  scope: Scope,
  timeoutMs = ASK_TIMEOUT_MS,
): Promise<{ status: number; body: Record<string, unknown> }> {
  const { headers } = jobScope(scope);
  const res = await apiFetch(`${adapterUrl()}/api/v1/ui/${path}`, {
    method: "POST",
    headers,
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(timeoutMs),
  });
  const j = await safeJson(res);
  if (!res.ok) {
    const code = typeof j.error === "string" ? j.error : undefined;
    const message = typeof j.message === "string" && j.message ? j.message : code;
    throw new AdapterError(
      message ?? `ui/${path} HTTP ${res.status}`,
      res.status,
      code,
      objList<{ path: string; reason: string }>(j.items),
      readCoverage(j.coverage),
    );
  }
  return { status: res.status, body: j };
}

function readSubmission(j: Record<string, unknown>): OfficeTaskSubmission {
  const jobId = str(j.job_id);
  if (!jobId) throw new AdapterError("the box returned no job_id", 502);
  return {
    jobId,
    status: (str(j.job_status) || "queued") as AdapterJobStatus,
    queuePosition: numOrNull(j.queue_position),
    files: numOrNull(j.files) ?? 0,
    skipped: numOrNull(j.skipped) ?? 0,
    proposalId: str(j.proposal_id) || undefined,
    sample: readSample(j.sample),
    suggestedSample: readSuggested(j.suggested_sample),
    schedule:
      j.schedule && typeof j.schedule === "object"
        ? readSchedule(j.schedule as Record<string, unknown>)
        : null,
    scheduleError: strOrNull(j.schedule_error),
  };
}

export type OfficeTaskInput = Scope & {
  query: string;
  folders: string[];
  files: string[];
  params?: Record<string, string>;
  lang?: string;
  conversationId?: string;
  /** The chat profile of the conversation: the box reads its history under it (R-M7). */
  profile?: ChatProfile;
  /** The search scope (R-K5); absent = every drive the box grants. */
  drives?: string[];
  /** E32: the file or library template the output follows (never data). */
  sample?: TaskSample;
  /** E32: the own report next to the filled sample (default off). */
  withReport?: boolean;
} & OfficeRunChoice;

/** A task on a named work pack: /ui/ask with `task`. */
export async function adapterTaskSubmit(input: OfficeTaskInput): Promise<OfficeTaskSubmission> {
  const { body } = await officeCall(
    "ask",
    {
      query: input.query,
      task: {
        folders: input.folders.length ? input.folders : undefined,
        files: input.files.length ? input.files : undefined,
        params: input.params && Object.keys(input.params).length ? input.params : undefined,
        sample: input.sample,
        with_report: input.sample && input.withReport ? true : undefined,
        run: input.run,
        types: input.types?.length ? input.types : undefined,
      },
      lang: input.lang,
      conversation_id: input.conversationId || undefined,
      profile: input.profile,
      drives: input.drives?.length ? input.drives : undefined,
      ...purposeFields(),
    },
    input,
  );
  return readSubmission(body);
}

export async function adapterTaskGet(jobId: string, scope: Scope = {}): Promise<OfficeTaskView> {
  const { body } = await officeCall("task/get", { job_id: jobId }, scope);
  return readTaskView(body);
}

export async function adapterTaskAnswer(
  jobId: string,
  answers: Record<string, string>,
  scope: Scope = {},
  added?: { folders: string[]; files: string[] },
): Promise<OfficeTaskSubmission> {
  const { body } = await officeCall(
    "task/answer",
    {
      job_id: jobId,
      answers,
      // R-M13: files named with the answer; the box checks each against the caller's drives.
      folders: added?.folders.length ? added.folders : undefined,
      files: added?.files.length ? added.files : undefined,
      ...purposeFields(),
    },
    scope,
  );
  return readSubmission(body);
}

/** R-M9: a finished task's result refined with a new message; the box reads it with
 *  the original request, the conversation and the result. */
export async function adapterTaskRefine(
  input: Scope & {
    jobId: string;
    query: string;
    lang?: string;
    profile?: ChatProfile;
    /** E32: undefined keeps the task's sample, null drops it, else names another. */
    sample?: TaskSample | null;
    withReport?: boolean;
  },
): Promise<OfficeTaskSubmission> {
  const { body } = await officeCall(
    "task/refine",
    {
      job_id: input.jobId,
      query: input.query,
      lang: input.lang,
      profile: input.profile,
      // JSON drops `undefined` (keep) and sends `null` (drop the sample)
      sample: input.sample,
      with_report: input.withReport,
      ...purposeFields(),
    },
    input,
  );
  return readSubmission(body);
}

export async function adapterTaskApprove(
  jobId: string,
  scope: Scope = {},
): Promise<{
  by?: string;
  at?: number;
  /** F2: the schedules this approval switched on (`error`: why one stayed waiting). */
  schedules?: (OfficeSchedule & { error: string | null })[];
}> {
  const { body } = await officeCall("task/approve", { job_id: jobId }, scope);
  const approved = (body.approved as { by?: string; at?: number }) ?? {};
  const schedules = objList<Record<string, unknown>>(body.schedules).map((v) => ({
    ...readSchedule(v),
    error: strOrNull(v.error),
  }));
  return schedules.length ? { ...approved, schedules } : approved;
}

/** The box renders the file and delivers it (drive, room or a stored copy). */
const TASK_SAVE_TIMEOUT_MS = 120_000;

export async function adapterTaskSave(
  jobId: string,
  format: "docx" | "xlsx" | "pptx" | "pdf" | undefined,
  scope: Scope = {},
  utcOffset?: number,
  output?: "template" | "report",
): Promise<OfficeSaveResult> {
  const { body } = await officeCall(
    "task/save",
    // R-Kö2: the browser's UTC offset (minutes east) names the file in its local time.
    { job_id: jobId, output, format, utc_offset: utcOffset },
    scope,
    TASK_SAVE_TIMEOUT_MS,
  );
  return {
    ok: body.ok === true,
    transferred: body.transferred === true,
    name: str(body.name),
    format: str(body.format) || format || "",
    size: numOrNull(body.size),
    path: str(body.path) || undefined,
    reason: str(body.reason) || undefined,
    download: str(body.download) || undefined,
    stored: body.stored === true,
    sha256: str(body.sha256) || undefined,
    drive: str(body.drive) || undefined,
    drive_name: str(body.drive_name) || undefined,
    output: str(body.output) || output,
  };
}

/** The slide pictures of a task's deck before it is saved (PNG data URLs). The box
 *  builds the deck as the save would and has it drawn; that may wait for another deck. */
const TASK_PREVIEW_TIMEOUT_MS = 300_000;

export async function adapterTaskPreview(
  jobId: string,
  output: "template" | "report" | undefined,
  scope: Scope = {},
  utcOffset?: number,
): Promise<{ pages: string[]; width: number | null }> {
  const { body } = await officeCall(
    "task/preview",
    { job_id: jobId, output, format: "pptx", utc_offset: utcOffset },
    scope,
    TASK_PREVIEW_TIMEOUT_MS,
  );
  return {
    pages: strList(body.pages)
      .filter((p) => /^[A-Za-z0-9+/=]+$/.test(p))
      .map((p) => `data:image/png;base64,${p}`),
    width: numOrNull(body.width),
  };
}

/** E33: a typical question of a fresh chat; profile texts come translated.
 *  E34: `subject`, an entity of the caller's scope to start from. */
export type ChatStarter = { id: string; label: string; template: string; subject?: string };

export type ChatStarters = {
  /** The relationship view's name from the domain profile; null: the default. */
  graphLabel: string | null;
  starters: ChatStarter[];
  source: "profile" | "documents";
  graph: boolean;
  /** E34 F3b: questions the box generated from the documents of the scope's
   *  drives (model output, sanitised by the box; shown as plain text). */
  docQuestions: DocQuestion[];
  /** Test 7, B4: no record rule of the profile admits the caller (no group):
   *  the protected records are hidden. A yes/no only. */
  recordsRestricted: boolean;
};

export type DocQuestion = { id: string; drive: string; question: string };

/** The typical questions for the caller's scope, in `lang` (a code: "hu"). A
 *  POST: the tile drops a GET's query string. */
export async function adapterStarters(
  input: Scope & { lang?: string; drives?: string[] },
): Promise<ChatStarters> {
  const { body } = await officeCall(
    "starters",
    { lang: input.lang, drives: input.drives?.length ? input.drives : undefined },
    input,
    15_000,
  );
  return {
    graphLabel: str(body.graph_label) || null,
    starters: objList<Record<string, unknown>>(body.starters)
      .map((s) => ({
        id: str(s.id),
        label: str(s.label),
        template: str(s.template),
        subject: str(s.subject) || undefined,
      }))
      .filter((s) => s.id && s.label && s.template),
    source: body.source === "profile" ? "profile" : "documents",
    graph: body.graph === true,
    docQuestions: objList<Record<string, unknown>>(body.doc_questions)
      .map((q) => ({ id: str(q.id), drive: str(q.drive), question: str(q.question) }))
      .filter((q) => q.id && q.question),
    recordsRestricted: body.records_restricted === true,
  };
}

/** E32 S2: the library templates the caller may choose as a sample (the box
 *  decides which: the Office AI all, the Matrix AI those of the scope's rooms). */
export async function adapterTemplateLibrary(
  scope: Scope & { drives?: string[] } = {},
): Promise<{ configured: boolean; templates: LibraryTemplate[] }> {
  const { body } = await officeCall(
    "templates/library/list",
    { drives: scope.drives?.length ? scope.drives : undefined },
    scope,
  );
  return {
    configured: body.configured === true,
    templates: objList<Record<string, unknown>>(body.templates)
      .filter((t) => typeof t.id === "string" && t.id)
      .map((t) => ({
        id: str(t.id),
        name: str(t.name) || str(t.id),
        format: str(t.format),
        template: t.template === true,
        size: numOrNull(t.size),
        uploadedAt: numOrNull(t.uploaded_at),
        notices: readNotices(t.notices),
        summary:
          t.summary && typeof t.summary === "object" ? (t.summary as Record<string, unknown>) : {},
        defaultMaster: t.default_master === true,
      })),
  };
}

/** Recognition and search over the scope: may take a content search. */
const TASK_SUGGEST_TIMEOUT_MS = 60_000;

export async function adapterTaskSuggest(
  input: Scope & {
    query: string;
    lang?: string;
    conversationId?: string;
    force?: boolean;
    drives?: string[];
  },
): Promise<{ kind: string; proposal: OfficeProposal | null }> {
  const { body } = await officeCall(
    "task/suggest",
    {
      query: input.query,
      lang: input.lang,
      conversation_id: input.conversationId || undefined,
      force: input.force === true,
      drives: input.drives?.length ? input.drives : undefined,
      ...purposeFields(),
    },
    input,
    TASK_SUGGEST_TIMEOUT_MS,
  );
  return { kind: str(body.kind), proposal: readProposal(body.proposal) };
}

export async function adapterTaskProposal(
  proposalId: string,
  scope: Scope = {},
): Promise<OfficeProposal | null> {
  const { body } = await officeCall("task/proposal", { proposal_id: proposalId }, scope);
  return readProposal(body);
}

export async function adapterTaskStart(
  input: Scope & {
    proposalId: string;
    folders: string[];
    files: string[];
    params?: Record<string, string>;
    lang?: string;
    profile?: ChatProfile;
    drives?: string[];
    /** E32: the sample the task follows (a chat answer on a sample brings it). */
    sample?: TaskSample;
    withReport?: boolean;
    /** F2 "Run and schedule": on when the first result is approved. */
    schedule?: OfficeScheduleChoice;
  } & OfficeRunChoice,
): Promise<OfficeTaskSubmission> {
  const { body } = await officeCall(
    "task/start",
    {
      proposal_id: input.proposalId,
      folders: input.folders,
      files: input.files,
      params: input.params && Object.keys(input.params).length ? input.params : undefined,
      lang: input.lang,
      profile: input.profile,
      drives: input.drives?.length ? input.drives : undefined,
      sample: input.sample,
      with_report: input.sample && input.withReport ? true : undefined,
      run: input.run,
      types: input.types?.length ? input.types : undefined,
      schedule: input.schedule
        ? {
            recurrence: input.schedule.recurrence,
            output: input.schedule.output,
            format: input.schedule.format,
            target: input.schedule.target,
            ...extrasBody(input.schedule),
          }
        : undefined,
      ...purposeFields(),
    },
    input,
  );
  return readSubmission(body);
}

export async function adapterTaskDismiss(proposalId: string, scope: Scope = {}): Promise<void> {
  await officeCall("task/dismiss", { proposal_id: proposalId }, scope);
}

export { AdapterError };
