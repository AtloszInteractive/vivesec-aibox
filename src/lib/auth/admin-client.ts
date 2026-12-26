// Browser side of the administration page of a standalone box (E27 S7).
//
// Two backends, both behind the login gate:
//   * the authentication service (users, directory, clock, sign-in events):
//     POST /auth/admin/<action>; the gate adds the session and checks CSRF;
//   * the adapter (rooms, ACL rules file, virus definitions, file events,
//     organisation templates): /api/v1/ui/admin/*, relayed with the signed
//     identity token.
// Inside the Matrix bootloader (E07b) both go through the ViVeSecBox frame
// socket instead: /api/v1/matrix/auth/admin/<action> and /api/v1/matrix/admin/*,
// which the tunnel gateway relays as the ViVeSecBox user's local account (for
// another app chosen in the switcher: under /api/v1/matrix/apps/<id>/). On the
// tile of a paired box (the Office AI) the adapter relays them itself:
// /api/v1/ui/auth/admin/<action> and /api/v1/ui/admin/*.
// Both check the admin role themselves; this module only shapes the calls.

import { appTunnelPrefix } from "@/lib/app-switch";
import { channelFetch, FrameCallError, isChannelDown } from "@/lib/rag/frame-channel";
import {
  errorFromBody,
  frameRejection,
  FrameRefusedError,
  withErrorsInBody,
} from "@/lib/rag/frame-rejection";
import { isEmbedded, isMatrixEmbed, tunnelPath } from "@/lib/rag/adapter-client";
import { followAuthSignal, gatePath, withCsrf } from "./client";

export class AdminError extends Error {
  constructor(
    readonly code: string,
    readonly status: number,
    readonly detail?: string,
    /** The rest of the refusal (e.g. the `field` and `code` of a bad numbering). */
    readonly info?: Record<string, unknown>,
  ) {
    super(code);
    this.name = "AdminError";
  }
}

const TIMEOUT_MS = 30_000;

function send(url: string, init: RequestInit): Promise<Response> {
  const tunnel = globalThis.frameSocketFetcher;
  if (tunnel)
    return channelFetch(tunnel, tunnelPath(url), withErrorsInBody(init))
      .then(errorFromBody)
      .catch(frameRejection);
  return fetch(url, withCsrf({ ...init, credentials: "same-origin", cache: "no-store" }));
}

async function call<T>(url: string, init: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await send(url, { ...init, signal: AbortSignal.timeout(TIMEOUT_MS) });
  } catch (reason) {
    if (reason instanceof FrameCallError) {
      // Only this call failed; the channel works (AK26). The detail names it.
      const seconds = (reason.ms / 1000).toFixed(1);
      throw new AdminError("no_answer", 0, `(${reason.path}, ${seconds} s: ${reason.detail})`);
    }
    if (isChannelDown(reason)) throw new AdminError("channel_lost", 0);
    // The ViVeSecBox frame socket may reject the AI Box's refusal (a 403, a 409)
    // without its body: the box did answer, so it is not "unreachable".
    if (reason instanceof FrameRefusedError) throw new AdminError("refused", 0);
    const refusedStatus = /\bHTTP (4\d\d)\b/.exec(reason instanceof Error ? reason.message : "");
    if (refusedStatus) throw new AdminError("refused", Number(refusedStatus[1]));
    throw new AdminError("network", 0);
  }
  followAuthSignal(res);
  let data: Record<string, unknown> = {};
  try {
    data = (await res.json()) as Record<string, unknown>;
  } catch {
    data = {};
  }
  if (!res.ok || data.ok === false) {
    throw new AdminError(
      typeof data.error === "string" ? data.error : `http_${res.status}`,
      res.status,
      typeof data.message === "string" ? data.message : undefined,
      data,
    );
  }
  return data as T;
}

function authAdmin<T>(action: string, body: Record<string, unknown> = {}): Promise<T> {
  // On a paired box's own tile the adapter relays the call for the ViVeSecBox
  // user's local account (adapter/service.py _auth_admin).
  const url = isMatrixEmbed()
    ? `${appTunnelPrefix()}auth/admin/${action}`
    : isEmbedded()
      ? `/api/v1/ui/auth/admin/${action}`
      : gatePath(`/auth/admin/${action}`);
  return call<T>(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

function adapterAdmin<T>(endpoint: string, body?: Record<string, unknown>): Promise<T> {
  return call<T>(`/api/v1/ui/admin/${endpoint}`, {
    method: body ? "POST" : "GET",
    headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
}

/* ------------------------------------------- questions from the documents (E34) */

/** One generated question; `text` is null when a document it was drawn from is
 *  no longer visible to this administrator (`withheld`). */
export type AdminDocQuestion = {
  id: string;
  hidden: boolean;
  sources: number;
  withheld: boolean;
  text: Record<"en" | "hu" | "da" | "de", string> | null;
};

export type AdminDocQuestionDrive = {
  drive: string;
  name: string;
  status: "ok" | "empty" | "failed" | "none";
  generated_at: number | null;
  error?: string | null;
  pending: boolean;
  questions: AdminDocQuestion[];
};

export type AdminDocQuestions = {
  enabled: boolean;
  quiet_seconds: number;
  drives: AdminDocQuestionDrive[];
};

export const listDocQuestions = () => adapterAdmin<AdminDocQuestions>("questions/list", {});

export const hideDocQuestion = (drive: string, id: string, hidden: boolean) =>
  adapterAdmin<{ ok: boolean }>("questions/hide", { drive, id, hidden });

export const regenerateDocQuestions = (drive: string) =>
  adapterAdmin<{ ok: boolean }>("questions/regenerate", { drive });

/* ------------------------------------------- every schedule of the app */

export type AdminSchedule = {
  schedule_id: string;
  owner: string;
  owner_name?: string;
  drive: string;
  kind: "matrix" | "office";
  title: string | null;
  recurrence: Record<string, unknown> | null;
  state: "active" | "paused" | "ended" | "awaiting_approval";
  paused_reason: string | null;
  paused_by: string | null;
  ended_reason: string | null;
  next_due: number | null;
  next_due_local: string | null;
  runs: number;
  target: string | null;
  created: number | null;
  last: { outcome?: string; reason?: string | null; at?: number; at_local?: string | null } | null;
};

export type AdminSchedules = { enabled: boolean; timezone: string; schedules: AdminSchedule[] };

// POST read: the tile and the Matrix bootloader drop a GET's query string.
export const listAdminSchedules = () => adapterAdmin<AdminSchedules>("schedules", {});

export const setAdminScheduleState = (scheduleId: string, pause: boolean) =>
  adapterAdmin<{ ok: boolean; schedule: AdminSchedule }>(
    pause ? "schedules/pause" : "schedules/resume",
    { schedule_id: scheduleId },
  );

/* ------------------------------------------------------------------ types */

export type AdminUser = {
  username: string;
  display_name: string;
  source: "local" | "ldap";
  roles: string[];
  groups: string[];
  drives: string[];
  status: "active" | "suspended";
  totp_enrolled: boolean;
  must_change_password: boolean;
  locked: boolean;
  locked_until: number | null;
  created_at: number;
  password_changed_at: number | null;
  last_login_at: number | null;
  directory_synced_at: number | null;
  sessions: number;
  /** The ViVeSecBox users that sign in as this account (the box's tunnel map). */
  vvs_users?: string[];
  /** The account's apps where the signed-in administrator is none: its name,
   *  groups, status, password and 2FA cannot be changed here. */
  account_admin_missing?: string[];
};

export type AuthEvent = {
  id: number;
  at: number;
  event: string;
  username: string;
  actor: string;
  client: string;
  detail: string;
};

export type ClockState = {
  state: "synchronized" | "unsynchronized" | "unknown";
  max_error_ms?: number;
  est_error_ms?: number;
  reason?: string;
};

export type AuthSystem = {
  now: number;
  clock: ClockState;
  totp_step_seconds: number;
  totp_tolerance_steps: number;
  directory: { state: "off" | "ready" | "invalid"; problem: string | null };
};

export type GroupMapEntry = { dn: string; name: string; roles: string[] };
export type GroupMap = { groups: GroupMapEntry[]; roles: Record<string, string[]> };

export type DirectoryInfo = {
  state: "off" | "ready" | "invalid";
  problem: string | null;
  urls: string[];
  base_dn: string;
  bind_dn: string;
  user_attribute: string;
  pins: number;
  ca_file: boolean;
  refresh_seconds: number;
  max_stale_seconds: number;
  users: number;
  map: GroupMap | null;
  map_error: string | null;
  map_version: string;
};

export type DirectoryCheck = {
  error?: string;
  service_bind?: string;
  groups?: { dn: string; name: string; roles: string[]; found: boolean }[];
  user?: {
    username: string;
    refused?: string;
    display_name?: string;
    groups?: string[];
    roles?: string[];
    drives?: string[];
    may_sign_in?: boolean;
  };
};

export type ScannerState = {
  reachable: boolean;
  engine: string | null;
  database: number | null;
  database_time: number | null;
  age_days: number | null;
  stale: boolean;
};

export type AdapterSystem = {
  now: number;
  scan: string;
  clamd: ScannerState;
  max_age_days: number;
  store: boolean;
  /** AI26: absent from an older adapter. */
  timezone?: TimezoneSummary;
  acl: {
    mode: string;
    configured: boolean;
    rules_error: string | null;
    rule_paths: number;
    default_classification: string | null;
    default_clearance: string | null;
  };
};

export type Room = { path: string; name: string; stored: boolean; indexed: boolean; files: number };

export type AclNode = {
  allow?: string[];
  deny?: string[];
  inherit?: boolean;
  classification?: string;
};

export type AclRules = {
  paths: Record<string, AclNode>;
  clearance?: Record<string, string>;
  default_classification?: string;
};

export type AclState = {
  configured: boolean;
  exists?: boolean;
  version?: string;
  rules?: AclRules | null;
  error?: string | null;
  levels: string[];
  settings: {
    default_classification: string | null;
    box_default_classification: string | null;
    default_clearance: string | null;
  };
};

export type StoreEvent = {
  ts: number;
  action: string;
  user: string;
  path: string;
  [detail: string]: unknown;
};

/* ------------------------------------------------------------------ users */

let extraRoles: string[] = [];

/** Roles this box knows beyond the built-in ones (ViveFlow's), from the last listUsers. */
export const boxRoles = () => extraRoles;

export const listUsers = () =>
  authAdmin<{ users: AdminUser[]; extra_roles?: string[] }>("users").then((r) => {
    extraRoles = r.extra_roles ?? [];
    return r.users;
  });

export type UserFields = {
  display_name?: string;
  roles?: string[];
  groups?: string[];
  drives?: string[];
};

export const createUser = (
  input: UserFields & { username: string; password: string; temporary: boolean },
) => authAdmin<{ user: AdminUser }>("users/create", input).then((r) => r.user);

export const updateUser = (
  username: string,
  fields: UserFields & { status?: "active" | "suspended" },
) => authAdmin<{ user: AdminUser }>("users/update", { username, ...fields }).then((r) => r.user);

export const deleteUser = (username: string) =>
  authAdmin<Record<string, never>>("users/delete", { username });

export const resetTotp = (username: string) =>
  authAdmin<{ user: AdminUser }>("users/reset-totp", { username }).then((r) => r.user);

export const unlockUser = (username: string) =>
  authAdmin<{ user: AdminUser }>("users/unlock", { username }).then((r) => r.user);

export const resetPassword = (username: string, password: string, temporary: boolean) =>
  authAdmin<{ user: AdminUser }>("users/reset-password", { username, password, temporary }).then(
    (r) => r.user,
  );

/* ------------------------------------------------------------------ system */

export type AuthSystemReading = AuthSystem & {
  /** box clock minus this browser's clock, in seconds (round trip halved) */
  offsetSeconds: number;
  roundTripMs: number;
};

export async function readAuthSystem(): Promise<AuthSystemReading> {
  const sent = Date.now();
  const system = await authAdmin<AuthSystem>("system");
  const received = Date.now();
  return {
    ...system,
    offsetSeconds: system.now - (sent + received) / 2000,
    roundTripMs: received - sent,
  };
}

export const readAdapterSystem = () => adapterAdmin<AdapterSystem>("system");

/* ------------------------------------------------------------------ directory */

export const readDirectory = () =>
  authAdmin<{ directory: DirectoryInfo }>("directory").then((r) => r.directory);

export const saveGroupMap = (map: GroupMap, base: string) =>
  authAdmin<{ directory: DirectoryInfo }>("directory/map", { map, base }).then((r) => r.directory);

export const checkDirectory = (username?: string) =>
  authAdmin<{ check: DirectoryCheck }>("directory/check", username ? { username } : {}).then(
    (r) => r.check,
  );

/* ------------------------------------------------------------------ rooms and ACL */

export const listRooms = () => adapterAdmin<{ rooms: Room[]; prefix: string }>("rooms");

export const createRoom = (name: string) =>
  adapterAdmin<{ room: Room }>("rooms/create", { name }).then((r) => r.room);

export const deleteRoom = (path: string) =>
  adapterAdmin<{ rules_removed: number }>("rooms/delete", { path });

export const readAcl = () => adapterAdmin<AclState>("acl");

export const saveAcl = (rules: AclRules, base: string) =>
  adapterAdmin<{ version: string; rules: AclRules }>("acl", { rules, base });

/* ------------------------------------------------------------------ reindexing a drive (AG8) */

export type ReindexRun = {
  drive: string;
  status: "queued" | "running" | "done" | "failed" | "cancelled";
  by: string;
  started_at: number | null;
  finished_at: number | null;
  total: number;
  processed: number;
  indexed: number;
  skipped: number;
  removed: number;
  failed: number;
  metrics: {
    total_seconds: number;
    fetch_seconds: number;
    fetch_max_seconds: number;
    rag_seconds: number;
    rag_max_seconds: number;
    extraction_seconds: number;
    embedding_seconds: number;
    chunks: number;
    embed_calls: number;
    slow_fetches: { path: string; seconds: number }[];
  };
  errors: { path: string; error: string }[];
  error: string | null;
};

export type ReindexDrive = {
  drive: string;
  name: string;
  /** "store": a room the box holds; "box": a ViVeSecBox drive read over the file channel. */
  kind: "store" | "box";
  files: number;
  run: ReindexRun | null;
};

export const listReindexDrives = () =>
  adapterAdmin<{ drives: ReindexDrive[]; channel: boolean | null }>("reindex/list", {});

export const startReindex = (drive: string) =>
  adapterAdmin<{ run: ReindexRun }>("reindex/start", { drive }).then((r) => r.run);

/* ------------------------------------------------------------------ events */

export const listAuthEvents = (options: { limit?: number; username?: string; before?: number }) =>
  authAdmin<{ events: AuthEvent[] }>("events", options).then((r) => r.events);

export const listStoreEvents = (limit: number) =>
  adapterAdmin<{ events: StoreEvent[] }>("events", { limit }).then((r) => r.events);

/* ------------------------------------------------------------------ work calendar (F2) */

export type WorkCalendarYear = {
  year: number;
  /** verified: the decree is in the kit; unverified: not published yet; computed: no data. */
  status: "verified" | "unverified" | "computed";
  source?: string | null;
  /** The span the decree version in the kit is in force (ISO dates). */
  in_force?: string | null;
  checked?: string | null;
  /** One text, or the texts per UI language. */
  note?: string | Partial<Record<"en" | "hu" | "da" | "de", string>> | null;
  rest_days: { date: string; kind?: string }[];
  working_weekend_days: { date: string; kind?: string }[];
  /** The administrator's own days of the year. */
  admin?: { holidays: string[]; workdays: string[] };
};

/** The administrator's own days: rest days (`holidays`) and working days, per year. */
export type WorkCalendarAdmin = Record<string, { holidays?: string[]; workdays?: string[] }>;

export type WorkCalendar = {
  configured: boolean;
  timezone?: string;
  years: WorkCalendarYear[];
  admin: { years?: WorkCalendarAdmin } | null;
  updated?: number | null;
  updated_by?: string | null;
  schedules_moved?: number;
};

export const readWorkCalendar = () => adapterAdmin<WorkCalendar>("workcalendar", {});

export const saveWorkCalendar = (years: WorkCalendarAdmin) =>
  adapterAdmin<WorkCalendar>("workcalendar/save", { years });

/* ------------------------------------------------------------------ templates (E18) */

export type FrameSummary = {
  page: { width_mm: number; height_mm: number; landscape: boolean };
  margins_mm: { top: number; right: number; bottom: number; left: number };
  headers: number;
  footers: number;
  pictures: number;
  links: number;
  fonts: { headings?: string; body?: string };
  added_styles: string[];
  bullets: "template" | "symbol";
  first_page: boolean;
  even_odd: boolean;
};

export type TemplateVersion = {
  id: string;
  name: string;
  size: number;
  sha256: string;
  uploaded_by: string;
  uploaded_at: number;
  summary: FrameSummary;
};

export type LayoutColumn = { column: string | null; label: string | null; width: number | null };

type Stamped<T> = { value: T; updated_by: string; updated_at: number } | null;

export type TemplatesState = {
  configured: boolean;
  error: string | null;
  docx: {
    active: string | null;
    versions: TemplateVersion[];
    activated_by?: string;
    activated_at?: number;
  };
  xlsx_layout: Stamped<LayoutColumn[]>;
  scan: string;
  columns: { id: string; labels: Record<"en" | "hu" | "da" | "de", string> }[];
  required: string[];
  limits: {
    max_bytes: number;
    max_columns: number;
    max_label: number;
  };
};

export type GeneratedFile = { name: string; content_type: string; content_b64: string };

/** A file sent as the raw request body; its name travels percent-encoded. The
 *  frame socket gets the bytes rather than a File it may not be able to carry. */
async function adapterUpload<T>(endpoint: string, file: File): Promise<T> {
  return call<T>(`/api/v1/ui/admin/${endpoint}`, {
    method: "POST",
    headers: {
      "Content-Type": "application/octet-stream",
      "X-Template-Name": encodeURIComponent(file.name),
    },
    body: globalThis.frameSocketFetcher ? await file.arrayBuffer() : file,
  });
}

/** A notice of the closed OOXML check the page tells the administrator about. */
export type TemplateNotice = { code: string; detail?: string };

/** The file as base64, read in the browser (no call stack limit on big files). */
function fileBase64(file: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(reader.error);
    reader.onload = () => {
      const url = String(reader.result);
      resolve(url.slice(url.indexOf(",") + 1));
    };
    reader.readAsDataURL(file);
  });
}

export const readTemplates = () => adapterAdmin<TemplatesState>("templates");

/** The ViVeSecBox tile relays no X- headers, so the name travels in the JSON body. */
export const uploadWordTemplate = async (file: File) =>
  adapterAdmin<TemplatesState & { version: TemplateVersion & { notices?: TemplateNotice[] } }>(
    "templates/docx",
    { name: file.name, content_b64: await fileBase64(file) },
  );

/* ------------------------------------------------------------------ template library (E32) */

export type LibraryEntry = {
  id: string;
  name: string;
  ext: string;
  format: "docx" | "xlsx" | "pptx";
  template: boolean;
  size: number;
  uploaded_by: string;
  uploaded_at: number;
  updated_by?: string;
  updated_at?: number;
  all_rooms: boolean;
  rooms: string[];
  default_master?: boolean;
  notices: TemplateNotice[];
  summary: { parts?: number; pictures?: number; sheets?: number; slides?: number };
};

export type LibraryState = {
  configured: boolean;
  error: string | null;
  /** False in the Office AI: every template is for every user. */
  assignment: boolean;
  scan: string;
  templates: LibraryEntry[];
  extensions: string[];
  limits: { max_bytes: number; max_templates: number; max_name: number; max_rooms: number };
};

const LIBRARY = "templates/library";

export const readLibrary = () => adapterAdmin<LibraryState>(`${LIBRARY}/list`, {});

export const uploadLibraryTemplate = async (file: File) =>
  adapterAdmin<LibraryState & { template: LibraryEntry }>(`${LIBRARY}/upload`, {
    name: file.name,
    content_b64: await fileBase64(file),
  });

export const renameLibraryTemplate = (id: string, name: string) =>
  adapterAdmin<LibraryState>(`${LIBRARY}/rename`, { id, name });

export const deleteLibraryTemplate = (id: string) =>
  adapterAdmin<LibraryState>(`${LIBRARY}/delete`, { id });

export const assignLibraryTemplate = (id: string, allRooms: boolean, rooms: string[]) =>
  adapterAdmin<LibraryState>(`${LIBRARY}/assign`, { id, all_rooms: allRooms, rooms });

export const setDefaultMaster = (id: string | null) =>
  adapterAdmin<LibraryState>(`${LIBRARY}/default`, { id });

export const activateWordTemplate = (id: string | null) =>
  adapterAdmin<TemplatesState>("templates/docx/activate", { id });

export const previewWordTemplate = (id: string | null, text: string, title: string) =>
  adapterAdmin<GeneratedFile>("templates/docx/preview", { id, text, title });

export const readSampleSheet = (file: File) =>
  adapterUpload<{ columns: LayoutColumn[] }>("templates/xlsx/read", file).then((r) => r.columns);

export const saveLayout = (columns: LayoutColumn[] | null) =>
  adapterAdmin<TemplatesState>("templates/xlsx", { columns });

/* ------------------------------------------------------------------ company profile (E12) */

export type FactState = "draft" | "effective" | "expired" | "archived";

export type FactSource = { path: string; page: number | null; quote: string };

export type FactInput = {
  id?: string;
  group: string;
  field: string;
  label: string;
  value: string;
  classification: string;
  valid_from: string | null;
  valid_to: string | null;
};

export type CompanyFact = FactInput & {
  id: string;
  state: FactState;
  source: FactSource | null;
  replaces: string | null;
  created_by: string;
  created_at: number;
  updated_by: string;
  updated_at: number;
};

export type ProfileGroup = {
  id: string;
  label: string;
  fields: { id: string; label: string; repeatable: boolean; named: boolean }[];
};

export type Extraction = {
  state: "idle" | "queued" | "running" | "done" | "cancelled" | "failed";
  user?: string;
  documents?: number;
  done?: number;
  parts?: number;
  proposals?: number;
  failed?: string[];
  error?: string;
  started_at?: number;
  finished_at?: number;
};

export type CompanyState = {
  configured: boolean;
  /** One profile for every AI app of the machine (ADAPTER_COMPANY_DIR). */
  shared?: boolean;
  error: string | null;
  revision: number;
  facts: CompanyFact[];
  schema: ProfileGroup[];
  states: FactState[];
  levels: string[];
  default_classification: string | null;
  extraction: Extraction;
  limits: { max_label: number; max_value: number; max_documents: number };
  /** The organisation's logo (R-A2), in the built-in look of every written file. */
  logo?: CompanyLogo | null;
  logo_limits?: { max_bytes: number; max_side: number; max_pixels: number; formats: string[] };
  /** AB8: this app asks for a case reference before every question and task. */
  case_ref_required?: boolean;
};

export type CompanyLogo = {
  format: "png" | "jpeg";
  content_type: string;
  width: number;
  height: number;
  size: number;
  sha256: string;
  updated_at: number | null;
};

export type FactHistoryEntry = {
  seq: number;
  ts: number;
  user: string;
  action: "create" | "edit" | "state" | "delete" | "propose" | "import" | "setting";
  fact: string;
  before: CompanyFact | null;
  after: CompanyFact | null;
  /** The app that made the change, in a shared profile. */
  app?: string;
};

export type ProfileDocument = { path: string; name: string; room: string };

export const readCompany = () => adapterAdmin<CompanyState>("company");

export const saveFact = (base: number, fact: FactInput) =>
  adapterAdmin<CompanyState>("company/fact", { base, fact });

export const setFactState = (base: number, id: string, state: FactState) =>
  adapterAdmin<CompanyState>("company/state", { base, id, state });

export const deleteFact = (base: number, id: string) =>
  adapterAdmin<CompanyState>("company/delete", { base, id });

export const restoreFact = (base: number, id: string, seq: number) =>
  adapterAdmin<CompanyState>("company/restore", { base, id, seq });

/** AB8: whether this app asks for a case reference before every question and task.
 *  The earlier switch; the case-number mode below replaces it (the latest word wins). */
export const setCaseRefRequired = (base: number, required: boolean) =>
  adapterAdmin<CompanyState>("company/settings", { base, case_ref_required: required });

export type CaseRefMode = "off" | "optional" | "required";
export type CaseReset = "never" | "yearly" | "monthly";
export type CaseNumbering = { template: string; prefix: string; start: number; reset: CaseReset };
export type CaseTokenHelp = {
  token: string;
  aliases: string[];
  /** year4 | year2 | month2 | sequence | sequence_padded | prefix */
  meaning: string;
  example: string;
};

/** This app's case-number settings with the next number (casenum.py). */
export type CaseNumbersView = {
  configured: boolean;
  shared: boolean;
  app: string;
  revision: number;
  /** The mode chosen here, or null when the configuration decides. */
  mode: CaseRefMode | null;
  effective_mode: CaseRefMode;
  asks_case_ref: boolean;
  numbering: CaseNumbering | null;
  numbering_valid: boolean;
  pattern: string | null;
  example: string | null;
  next: string | null;
  next_error: string | null;
  modes: CaseRefMode[];
  resets: CaseReset[];
  tokens: CaseTokenHelp[];
  limits: {
    max_template: number;
    max_prefix: number;
    max_width: number;
    max_start: number;
    max_case_ref: number;
  };
};

export type CaseNumberPreview = {
  next: string | null;
  next_error: string | null;
  first: string;
  pattern: string;
  canonical: string;
};

/** The field and code a refused numbering names (`invalid_case_numbering`). */
export type CaseNumberingProblem = { field: string; code: string; message: string };

export function caseNumberingProblem(error: unknown): CaseNumberingProblem | null {
  if (!(error instanceof AdminError) || error.code !== "invalid_case_numbering") return null;
  const { field, code } = error.info ?? {};
  if (typeof field !== "string" || typeof code !== "string") return null;
  return { field, code, message: error.detail ?? "" };
}

// POST for every call, also the read: the tile drops a GET's query string.
export const readCaseNumbers = () => adapterAdmin<CaseNumbersView>("case-numbers", {});

export const saveCaseNumbers = (
  base: number,
  settings: { mode: CaseRefMode; numbering: CaseNumbering | null },
) => adapterAdmin<CaseNumbersView>("case-numbers/save", { base, ...settings });

export const previewCaseNumbering = (numbering: CaseNumbering) =>
  adapterAdmin<CaseNumberPreview>("case-numbers/preview", { ...numbering });

/* ------------------------------------------------ the machine's VAT rates (vat.py) */

export type VatCategory = "standard" | "reduced" | "zero" | "exempt" | "reverse";

export type VatRate = {
  /** ISO 3166 two-letter code (GR for Greece, GB for the United Kingdom). */
  country: string;
  rate: number;
  category: VatCategory;
  valid_from: string | null;
  valid_to: string | null;
  note: string | null;
};

export type VatRateTable = { home: string | null; rates: VatRate[] };

/** One VAT rate table for every app of the machine, with a starting list to check. */
export type VatRatesView = {
  configured: boolean;
  shared: boolean;
  revision: number;
  table: VatRateTable & { updated_by: string | null; updated_at: number | null };
  categories: VatCategory[];
  suggestions: VatRate[];
  suggestions_as_of: string;
  limits: { max_rates: number; max_note: number };
};

/** The entry and the reason of a refused table (`invalid_vat_rates`). */
export type VatRatesProblem = { field: string; code: string; message: string };

export function vatRatesProblem(error: unknown): VatRatesProblem | null {
  if (!(error instanceof AdminError) || error.code !== "invalid_vat_rates") return null;
  const { field, code } = error.info ?? {};
  if (typeof field !== "string" || typeof code !== "string") return null;
  return { field, code, message: error.detail ?? "" };
}

export const readVatRates = () => adapterAdmin<VatRatesView>("vat-rates", {});

export const saveVatRates = (base: number, table: VatRateTable) =>
  adapterAdmin<VatRatesView>("vat-rates/save", { base, table });

// POST, not GET: inside the ViVeSecBox (tile, Matrix bootloader) the tunnel
// drops the query string of a GET.
export const readFactHistory = (id: string) =>
  adapterAdmin<{ history: FactHistoryEntry[] }>("company/history", { id }).then((r) => r.history);

export const listProfileDocuments = (query: string) =>
  adapterAdmin<{ documents: ProfileDocument[]; truncated: boolean }>("company/documents", {
    q: query,
  });

export const startExtraction = (paths: string[]) =>
  adapterAdmin<CompanyState>("company/extract", { paths });

export const cancelExtraction = () => adapterAdmin<CompanyState>("company/extract/cancel", {});

/** R-A2: a PNG or JPEG the box checks, cleans and keeps as the organisation's logo. */
export const uploadCompanyLogo = async (file: File) =>
  adapterAdmin<CompanyState>("company/logo", { content_b64: await fileBase64(file) });

export const deleteCompanyLogo = () => adapterAdmin<CompanyState>("company/logo/delete", {});

/** The logo itself as a data: URL (the same read every user has). */
export const readCompanyLogoImage = () =>
  call<{ content_type: string; content_b64: string }>("/api/v1/ui/company/logo", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: "{}",
  }).then((r) =>
    /^image\/(png|jpeg)$/.test(r.content_type)
      ? `data:${r.content_type};base64,${r.content_b64}`
      : null,
  );

/* ------------------------------------------------------------------ updates (E07) */

export type UpdateStep = "verify" | "snapshot" | "load" | "kit" | "install" | "data";

export type UpdateStatus =
  | "never"
  | "off"
  | "current"
  | "downloading"
  | "ready"
  | "blocked"
  | "error"
  | "installing"
  | "rolling_back"
  | "failed"
  | "broken";

/** The host updater's state as the adapter passes it on (adapter/updates.py clean_state). */
export type UpdateState = {
  status: UpdateStatus;
  blocked_reason: "license" | null;
  license: {
    required: boolean;
    state: string;
    reason: string;
    license_id: string;
    licensee: string;
    expires: string | null;
    grace_until: string | null;
    days_left: number | null;
    bound: boolean;
    machine_ids: string[];
  } | null;
  license_upload: { accepted: boolean; reason: string; id: string | null } | null;
  installed: string | null;
  channel: string | null;
  checked_at: string | null;
  error: string | null;
  step: UpdateStep | null;
  step_at: string | null;
  interrupted: boolean;
  /** The further instances (e.g. the Office AI) one release updates together with this one. */
  instances?: string[];
  available: {
    version: string;
    label: string | null;
    notes: Partial<Record<"en" | "hu" | "da" | "de", string>>;
    security: boolean;
    data_copy: boolean;
    reindex: boolean;
    published: string | null;
    min_from: string | null;
    download_bytes: number | null;
    downloaded: boolean;
  } | null;
  last: {
    version: string;
    previous: string | null;
    data_copy: boolean;
    started_at: string | null;
    finished_at: string | null;
    failed_at: string | null;
  } | null;
  history: {
    version: string | null;
    at: string | null;
    result: "installed" | "rolled_back";
    data_restored: boolean;
  }[];
  pending: { since_seconds: number; stuck: boolean } | null;
};

export const readUpdate = () =>
  adapterAdmin<{ enabled: boolean; update: UpdateState | null }>("update");

export const installUpdate = (version: string) =>
  adapterAdmin<{ update: UpdateState }>("update/install", { version });

export const rollbackUpdate = (restoreData: boolean) =>
  adapterAdmin<{ update: UpdateState }>("update/rollback", { restore_data: restoreData });

export const uploadLicense = (content_b64: string) =>
  adapterAdmin<{ update: UpdateState }>("update/license", { content_b64 });

/** Asks the host updater to check the update server now instead of at its next timer run. */
export const checkUpdate = () => adapterAdmin<{ update: UpdateState }>("update/check", {});

/* ------------------------------------------------------------------ virus definitions (Y1) */

export const CLAMAV_FILES = ["main.cvd", "daily.cvd", "bytecode.cvd"] as const;
export type ClamavFile = (typeof CLAMAV_FILES)[number];

/** The host's definition state as the adapter passes it on (adapter/clamav_defs.py clean_state). */
export type ClamavHostState = {
  status: "running" | "updated" | "up_to_date" | "failed" | null;
  action: "download" | "upload" | null;
  by: string | null;
  at: string | null;
  finished_at: string | null;
  error: string | null;
  detail: string | null;
  files: Partial<Record<ClamavFile, number>>;
  clamd: string | null;
  online: boolean;
  last_download_at: string | null;
  download_every_seconds: number;
};

/** An uploaded file; version and build are what its header claims, checked only on installation. */
export type ClamavUpload = {
  name: ClamavFile;
  size: number;
  complete: boolean;
  version: number | null;
  build: string | null;
};

export type ClamavDefs =
  | { available: false }
  | {
      available: true;
      host: ClamavHostState;
      pending: { since_seconds: number; stuck: boolean; action: string | null } | null;
      uploads: ClamavUpload[];
      file_max: number;
      chunk_max: number;
    };

export const readClamavDefs = () => adapterAdmin<ClamavDefs>("clamav");

// Raw bytes per call: its base64 JSON stays far below the relays' body limits.
const CLAMAV_CHUNK = 2 * 1024 * 1024;

/** Uploads a .cvd file in chunks; `onProgress` gets the bytes sent so far. */
export async function uploadClamavFile(
  file: File,
  name: ClamavFile,
  onProgress: (sent: number) => void,
): Promise<ClamavUpload> {
  let offset = 0;
  for (;;) {
    const end = Math.min(file.size, offset + CLAMAV_CHUNK);
    const data = await fileBase64(file.slice(offset, end));
    const { upload } = await adapterAdmin<{ upload: ClamavUpload }>("clamav/upload", {
      name,
      offset,
      total: file.size,
      data,
    });
    onProgress(end);
    if (end >= file.size) return upload;
    offset = end;
  }
}

export const discardClamavUploads = () => adapterAdmin<ClamavDefs>("clamav/discard", {});

export const downloadClamavDefs = () => adapterAdmin<ClamavDefs>("clamav/download", {});

export const installClamavUploads = () => adapterAdmin<ClamavDefs>("clamav/install", {});

/* ------------------------------------------------------------ box time zone (AI26) */

/** The machine's zone as the adapter passes on the host's state (adapter/box_timezone.py). */
export type TimezoneSummary = {
  /** False: no host side (Jetson, an older kit); only `zone` (the adapter's own) is known. */
  available: boolean;
  zone: string | null;
  running_zone: string | null;
  /** An administrator confirmed the zone matrix.conf holds (else the pages warn). */
  confirmed: boolean;
  confirmed_by?: string | null;
  confirmed_at?: string | null;
  conf_zone?: string | null;
  host_zone?: string | null;
  status?: "running" | "applied" | "failed" | null;
  requested?: string | null;
  by?: string | null;
  at?: string | null;
  finished_at?: string | null;
  error?: string | null;
  restarted?: boolean;
  pending?: { since_seconds: number; stuck: boolean; zone: string | null } | null;
};

export type TimezoneView = TimezoneSummary & {
  /** The zones the host accepts (timedatectl list-timezones); empty when it did not tell. */
  zones: string[];
};

export const readTimezone = () => adapterAdmin<TimezoneView>("timezone");

export const setTimezone = (zone: string) => adapterAdmin<TimezoneView>("timezone/set", { zone });

/** The browser's IANA zone, or null. */
export function browserTimezone(): string | null {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || null;
  } catch {
    return null;
  }
}

/* ------------------------------------------------------------------ box power (E70) */

export type PowerAction = "poweroff" | "reboot";
export type PowerMode = "wait" | "now";

/** The machine's status the host writes every minute (adapter/box_power.py clean_host). */
export type PowerHost = {
  at: number | null;
  boot_id: string | null;
  booted_at: number | null;
  uptime_seconds: number | null;
  load: [number, number, number] | null;
  cpus: number | null;
  cpu_temp_c: number | null;
  memory: { total: number | null; available: number | null };
  disks: { name: "system" | "data" | "models"; total: number | null; free: number | null }[];
  gpu: {
    name: string | null;
    util: number | null;
    temp_c: number | null;
    power_w: number | null;
  } | null;
  vault: { configured: boolean; open: boolean };
  enabled: boolean;
  update_busy: boolean;
  drain_minutes: number | null;
  /** The power button waits for the tasks too (MATRIX_POWER_BUTTON). */
  button: boolean;
};

export type PowerPhase = "idle" | "refused" | "draining" | "stopping" | "cancelled" | "failed";
/** An administration page, the power button, or the machine itself (a shell). */
export type PowerSource = "page" | "button" | "system";

/** The shutdown under way and the last one (adapter/box_power.py clean_state). */
export type PowerState = {
  phase: PowerPhase;
  action: PowerAction | null;
  mode: PowerMode | null;
  by: string | null;
  instance: string | null;
  source: PowerSource;
  /** Draining after the power button: it waits for an update to finish. */
  update_busy: boolean;
  at: number | null;
  requested_at: number | null;
  deadline: number | null;
  reason:
    | "update_running"
    | "power_off"
    | "jobs_done"
    | "timeout"
    | "now"
    | "cancelled"
    | "stale_request"
    | "failed"
    | "system"
    | "other"
    | null;
  error: string | null;
  instances: { name: string; running: number | null; queued: number | null; reported: boolean }[];
  last: {
    action: PowerAction;
    by: string | null;
    source: PowerSource;
    issued_at: number | null;
    booted_at: number | null;
    services_stopped_seconds: number | null;
  } | null;
};

export type PowerView = {
  enabled: boolean;
  host?: PowerHost | null;
  host_current?: boolean;
  power?: PowerState;
  pending?: {
    action: PowerAction | "cancel" | "now" | null;
    since_seconds: number;
    stuck: boolean;
  } | null;
  update_busy?: boolean;
  /** This instance's own heavy jobs. */
  jobs?: { running: number; queued: number };
};

export const readPower = () => adapterAdmin<PowerView>("power");

/** Shut down or restart the machine (every instance), or cancel / hurry a shutdown that waits. */
export const requestPower = (action: PowerAction | "cancel" | "now", mode?: PowerMode) =>
  adapterAdmin<PowerView>("power/request", mode ? { action, mode } : { action });
