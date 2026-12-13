// UI data layer for relationship analysis (E26) over /api/v1/ui/graph/*.
// Plain async functions like rag.functions.ts: the embedded UI reaches the
// adapter through the ViVeSecBox tunnel, never through framework routes.

import {
  adapterGraph,
  AdapterGraphError,
  adapterQueryLog,
  adapterReread,
  adapterSkipped,
  storeDelete,
  type AdapterQueryLog,
  type AdapterQueryLogRecord,
  type AdapterSkipped,
} from "../rag/adapter-client";

export type IndexSkipped = AdapterSkipped;
export type QueryLog = AdapterQueryLog;
export type QueryLogRecord = AdapterQueryLogRecord;

export type GraphEntityType =
  | "person"
  | "organization"
  | "place"
  | "identifier"
  | "event"
  | "object";

export type GraphAttribute = { name: string; value: string; doc_id: string; page?: number | null };

export type GraphNode = {
  id: string;
  type: GraphEntityType;
  subtype: string;
  label: string;
  aliases: string[];
  mentions: number;
  documents: string[];
  attributes: GraphAttribute[];
};

export type GraphEvidence = {
  doc_id: string;
  page?: number | null;
  quote: string;
  method: string;
  confidence: number;
};

export type GraphEdge = {
  id: string;
  type: string;
  a: string;
  b: string;
  start: string | null;
  end: string | null;
  raw_label: string;
  weak: boolean;
  confidence: number;
  evidence: GraphEvidence[];
};

export type GraphDocument = { corpus_id: string; source_path: string; title: string; kind: string };
export type GraphDocuments = Record<string, GraphDocument>;

/** Who exported a picture, for which case and when -- as the box knows it. */
export type GraphWatermark = {
  user: string;
  case_ref?: string | null;
  legal_basis?: string | null;
  at: string;
};

export type GraphTimelineItem = {
  date: string;
  end: string | null;
  type: string;
  other: GraphNode;
  evidence: GraphEvidence[];
};

export type GraphLabel = Partial<Record<"en" | "hu" | "da" | "de", string>>;
export type GraphSubtype = {
  id: string;
  type: GraphEntityType;
  label: GraphLabel;
  /** A place known only inside a larger one (a cell inside an institution). */
  within?: string[];
  structured_only?: boolean;
};
export type GraphRelationType = {
  id: string;
  label: GraphLabel;
  from: GraphEntityType[];
  to: GraphEntityType[];
  synonyms: string[];
  symmetric?: boolean;
  presence?: boolean;
  holding?: boolean;
  protected?: boolean;
  structured_only?: boolean;
  from_subtypes?: string[];
  to_subtypes?: string[];
};
export type GraphIdentifierPattern = {
  id: string;
  subtype: string;
  label: GraphLabel;
  regex: string;
  normalize: string;
};
/** E33: one typical question of a fresh chat. E34: `subject` (an entity type or
 *  subtype id) asks the box for a starting entity of that kind. */
export type GraphStarter = {
  id: string;
  label: GraphLabel;
  template: GraphLabel;
  needs: string[];
  subject?: string;
};
/** E33: what the UI shows for this industry. */
export type GraphProfileUi = {
  graph_label?: GraphLabel;
  starters?: GraphStarter[];
  /** E34: the questions with the most data in the user's scope first. */
  rank_starters?: boolean;
  copresence_hint?: GraphLabel;
  protected_hint?: GraphLabel;
  /** E34: the entity kinds offered the "same place at the same time" question. */
  copresence_subtypes?: string[];
  /** E34: the analyst planner's examples, one English line per key. */
  planner_examples?: Record<string, string>;
};
export type GraphProfile = {
  id: string;
  version: number;
  name: GraphLabel;
  description?: string;
  entity_subtypes: GraphSubtype[];
  relation_types: GraphRelationType[];
  identifier_patterns?: GraphIdentifierPattern[];
  ui?: GraphProfileUi;
} & Record<string, unknown>;
/** A bundled industry template, as /profile/get lists it. */
export type GraphProfileTemplate = {
  id: string;
  version: number;
  name: GraphLabel;
  description: string;
};
/** What saving a profile did, or would do (dry_run). */
export type GraphProfileSaved = {
  profile: GraphProfile;
  reprocess_required: boolean;
  persisted: boolean;
  dry_run?: boolean;
};

/** One suggestion of graph_service/profile_suggest.py; the administrator may
 *  edit it before applying. Never carries a quote, a name or a value. */
export type GraphSuggestion = {
  key: string;
  /** E34 F5: `starter`, a typical question for a relation type with data. */
  kind: "relation" | "identifier" | "starter";
  action: "new" | "synonym" | "ignore" | "known" | "existing";
  source?: "model" | "rule";
  // relation
  label?: string;
  variants?: string[];
  relation?: string;
  id?: string;
  labels?: GraphLabel;
  from?: GraphEntityType[];
  to?: GraphEntityType[];
  fit?: number;
  ends?: { from: GraphEntityType; to: GraphEntityType; count: number }[];
  // starter: labels is the button text, template the question
  template?: GraphLabel;
  needs?: string[];
  // identifier
  shape?: string;
  regex?: string;
  normalize?: string;
  subtype?: string;
  support: {
    relations?: number;
    documents: number;
    stale_documents?: number;
    values?: number;
  };
};

export type GraphProfileSuggestions = {
  items: GraphSuggestion[];
  known: GraphSuggestion[];
  model: "used" | "unused" | "off" | "failed";
  profile: { id: string; version: number };
  scanned: { relations: number; identifiers: number; cut: boolean };
};

export type GraphProfileChange =
  | { change: "relation"; relation: string }
  | { change: "synonyms"; relation: string; added: string[] }
  | { change: "pattern"; subtype: string; new_subtype: boolean }
  | { change: "starter"; starter: string };

/** What the caller's visible documents say of one side of a review pair. */
export type GraphReviewSide = {
  subtype: string;
  attributes: { name: string; value: string }[];
  /** What the person holds: phone, ID card, vehicle, address. */
  identifiers: { id: string; label: string; subtype: string }[];
  documents: { doc_id: string; path: string; name: string }[];
  links: {
    type: string;
    raw_label: string;
    other: string;
    other_id: string;
    other_type: string;
    start: string | null;
    end: string | null;
    quote: string;
    doc_id: string;
  }[];
  counts: { documents: number; links: number };
};

export type GraphReviewField = {
  name: string;
  a: string[];
  b: string[];
  state: "same" | "conflict" | "different" | "a_only" | "b_only";
};

export type GraphReviewItem = {
  a: string;
  b: string;
  score: number;
  reason: string;
  doc_id: string;
  names: string[];
  a_label?: string;
  b_label?: string;
  a_subtype?: string;
  b_subtype?: string;
  a_info?: GraphReviewSide;
  b_info?: GraphReviewSide;
  fields?: GraphReviewField[];
};

export type GraphReviewList = {
  review: GraphReviewItem[];
  /** After the name and reason filters. */
  total: number;
  /** Every open pair in the caller's scope. */
  open_total: number;
  reasons: Record<string, number>;
  /** Different roles linked by the name alone, left out unless asked for. */
  role_mismatch?: number;
};

export type GraphReviewDecision = {
  a: string;
  b: string;
  decision: "merge" | "separate";
  by: string;
  at: number | null;
  score: number | null;
  reason: string;
  a_label: string;
  b_label: string;
  undoable: boolean;
};

export type GraphStatus = {
  queued: number;
  busy: boolean;
  running: { source_path: string; started: number } | null;
  totals: Record<string, number>;
  recent: {
    doc_id: string;
    source_path: string;
    status: string;
    error?: string;
    stats?: Record<string, unknown>;
  }[];
  forward: { pending: number; counts: Record<string, number> };
  gpu?: { foreground_active: number; background_active: boolean; background_waiting: number };
};

/** Why a graph call failed, as the UI shows it. */
export type GraphFailure =
  | "disabled"
  | "extraction_off"
  | "forbidden"
  | "syncing"
  | "purpose"
  | "no_room"
  | "timeout"
  | "not_found"
  | "rejected"
  | "error";

export function graphFailure(err: unknown): GraphFailure {
  if (err instanceof AdapterGraphError) {
    if (err.status === 428) return "purpose";
    if (/\bno_drive\b|Missing VVS-Drive/i.test(err.message)) return "no_room";
    if (err.status === 403) return "forbidden";
    if (err.status === 503 && /synchronis/i.test(err.message)) return "syncing";
    if (err.status === 503 && /extraction/i.test(err.message)) return "extraction_off";
    if (err.status === 503) return "disabled";
    if (err.status === 404) return "not_found";
    if (err.status >= 400 && err.status < 500) return "rejected";
  }
  if (err instanceof Error && (err.name === "TimeoutError" || err.name === "AbortError"))
    return "timeout";
  return "error";
}

/** The box's own words for a refused call ("rejected", "not_found"), shown beside the text. */
export function graphFailureDetail(err: unknown): string {
  return err instanceof AdapterGraphError ? err.message : "";
}

type WithDocs<T> = T & { documents: GraphDocuments };

/** Entities one neighbourhood may bring (the graph service allows 2000). */
export const NEIGHBOURHOOD_LIMIT = 2000;

function query<T>(drive: string, name: string, params: Record<string, unknown>) {
  return adapterGraph<WithDocs<T>>("query", { query: name, params }, drive);
}

export const graphApi = {
  find: (drive: string, text: string) =>
    query<{ entities: GraphNode[] }>(drive, "find", { text, limit: 30 }),
  entity: (drive: string, id: string) =>
    query<{ entity: GraphNode; edges: GraphEdge[] }>(drive, "entity", { id }),
  neighborhood: (drive: string, id: string, hops: number) =>
    query<{ nodes: GraphNode[]; edges: GraphEdge[]; truncated: boolean; compact?: boolean }>(
      drive,
      "neighborhood",
      // A large answer comes without quotes (E26f); `entity` brings them.
      { id, hops, limit: NEIGHBOURHOOD_LIMIT, compact: true },
    ),
  path: (drive: string, a: string, b: string) =>
    query<{ path: { nodes: GraphNode[]; edges: GraphEdge[]; hops: number } | null }>(
      drive,
      "path",
      { a, b, max_hops: 6 },
    ),
  timeline: (drive: string, id: string) =>
    query<{ timeline: GraphTimelineItem[] }>(drive, "timeline", { id }),
  status: (drive: string) => adapterGraph<GraphStatus>("status", {}, drive),
  /** E10b: what the search cannot read in this scope (not a graph call). */
  skipped: (drive: string) => adapterSkipped(drive),
  reread: (drive: string, target: { paths: string[] } | { reason: string }) =>
    adapterReread(drive, target),
  /** Standalone box: remove a stored file (index first, then the disk). */
  deleteStored: (drive: string, path: string) => storeDelete(drive, path),
  /** The query log: the caller's own records, everyone's for a leader (not a graph call). */
  queryLog: (
    drive: string,
    filter: {
      from?: string;
      to?: string;
      user?: string;
      caseRef?: string;
      caseRefExact?: boolean;
      offset?: number;
      before?: string;
    },
  ) => adapterQueryLog(drive, filter),
  // Every listed pair carries both sides' details, so a page stays small.
  reviewList: (
    drive: string,
    filter: { q?: string; reason?: string; offset?: number; include_role_mismatch?: boolean } = {},
  ) => adapterGraph<GraphReviewList>("review/list", { limit: 50, ...filter }, drive),
  reviewDecide: (drive: string, a: string, b: string, decision: "merge" | "separate") =>
    adapterGraph<{ decided: string }>("review/decide", { a, b, decision }, drive),
  reviewDecideMany: (
    drive: string,
    pairs: { a: string; b: string }[],
    decision: "merge" | "separate",
  ) =>
    adapterGraph<{
      decided: string;
      done: number;
      skipped: { a: string; b: string; error: string }[];
    }>("review/decide", { pairs, decision }, drive),
  reviewHistory: (drive: string, offset = 0) =>
    adapterGraph<{ history: GraphReviewDecision[]; total: number; can_undo: boolean }>(
      "review/history",
      { limit: 100, offset },
      drive,
    ),
  reviewUndo: (drive: string, a: string, b: string) =>
    adapterGraph<{ undone: string; documents: number; failed: unknown[] }>(
      "review/undo",
      { a, b },
      drive,
    ),
  profile: (drive: string) =>
    adapterGraph<{
      profile: GraphProfile;
      templates: GraphProfileTemplate[];
      can_edit: boolean;
      can_import?: boolean;
    }>("profile/get", {}, drive),
  /** Saves the profile as a new version; `dryRun` only validates it on the box
   *  and says whether documents must be read again. */
  saveProfile: (drive: string, profile: unknown, dryRun = false) =>
    adapterGraph<GraphProfileSaved>("profile/set", { profile, dry_run: dryRun }, drive),
  /** A bundled template whole (graph administrators). */
  profileTemplate: (drive: string, id: string) =>
    adapterGraph<{ profile: GraphProfile }>("profile/template", { id }, drive),
  /** What extraction kept that the profile lacks (graph admins; one model call,
   *  which waits for the GPU, hence the long timeout). */
  profileSuggest: (drive: string) =>
    adapterGraph<GraphProfileSuggestions>("profile/suggest", {}, drive, 660_000),
  profileSuggestApply: (drive: string, items: GraphSuggestion[]) =>
    adapterGraph<{ profile: GraphProfile; changes: GraphProfileChange[] }>(
      "profile/suggest/apply",
      { items },
      drive,
    ),
  dossier: (drive: string, id: string, format: "docx" | "pdf", lang: string) =>
    adapterGraph<GraphDossier>("dossier", { id, format, lang }, drive),
  /** Log a picture export (purpose-bound) and get the watermark it must carry. */
  imageLog: (
    drive: string,
    req: { format: "png" | "svg"; view: "2d" | "3d"; nodes: number; edges: number },
  ) => adapterGraph<GraphWatermark>("image/log", req, drive),
  /** One investigation table as XLSX, rebuilt on the box within the caller's
   *  current access: "download" returns the file, "drive" saves it like /ui/save. */
  investigationExport: (
    drive: string,
    req: {
      start: string;
      levels: number;
      drives?: string[];
      auditId?: string;
      lang: string;
      deliver: "download" | "drive";
      sharedContact?: boolean;
    },
  ) =>
    adapterGraph<GraphInvestigationExport>(
      "investigation/export",
      {
        start: req.start,
        levels: req.levels,
        drives: req.drives?.length ? req.drives : undefined,
        audit_id: req.auditId,
        lang: req.lang,
        deliver: req.deliver,
        shared_contact: req.sharedContact || undefined,
      },
      drive,
    ),
  /** The subgraph of one investigation table (BV 1.3 / 2.3), rebuilt on the box
   *  within the caller's current access, in the neighbourhood shape. */
  investigationGraph: (
    drive: string,
    req: {
      start: string;
      levels: number;
      drives?: string[];
      auditId?: string;
      sharedContact?: boolean;
    },
  ) =>
    adapterGraph<GraphInvestigationView>(
      "investigation/graph",
      {
        start: req.start,
        levels: req.levels,
        drives: req.drives?.length ? req.drives : undefined,
        audit_id: req.auditId,
        shared_contact: req.sharedContact || undefined,
        compact: true,
      },
      drive,
    ),
  /** BV 1.4 / 2.4: what the documents say about each person of an investigation
   *  table, as a background task. The box rebuilds the table when the task runs;
   *  the result comes back as a finished background task (an answer card). */
  investigationSummaries: (
    drive: string,
    req: {
      start: string;
      levels: number;
      drives?: string[];
      auditId?: string;
      lang: string;
      sharedContact?: boolean;
    },
  ) =>
    adapterGraph<GraphInvestigationSummaries>(
      "investigation/summaries",
      {
        start: req.start,
        levels: req.levels,
        drives: req.drives?.length ? req.drives : undefined,
        audit_id: req.auditId,
        lang: req.lang,
        shared_contact: req.sharedContact || undefined,
      },
      drive,
    ),
  reprocessStatus: (drive: string) =>
    adapterGraph<GraphReprocessStatus>("reprocess/status", {}, drive),
  reprocessStart: (drive: string, pathPrefix: string) =>
    adapterGraph<{ run: GraphReprocessRun }>(
      "reprocess/start",
      { path_prefix: pathPrefix || undefined },
      drive,
    ),
  reprocessCancel: (drive: string) =>
    adapterGraph<{ run: GraphReprocessRun }>("reprocess/cancel", {}, drive),
  /** E28: the structured sources of the profile (graph administrators), and
   *  the file types an export may come in. */
  importSources: (drive: string) =>
    adapterGraph<{ sources: GraphImportSource[]; formats?: string[] }>("import/sources", {}, drive),
  /** E28: one periodic export into a folder; answers within `wait` seconds or
   *  with the job still running (then `importStatus`). */
  importRecords: (
    drive: string,
    req: {
      source: string;
      asOf: string;
      folder: string;
      filename: string;
      contentB64: string;
      mode?: "delta" | "full";
      force?: boolean;
    },
  ) =>
    adapterGraph<GraphImportAnswer>(
      "import",
      {
        source: req.source,
        as_of: req.asOf,
        folder: req.folder,
        filename: req.filename,
        content_b64: req.contentB64,
        mode: req.mode,
        force: req.force || undefined,
        wait: 20,
      },
      drive,
    ),
  importStatus: (drive: string, job: string) =>
    adapterGraph<GraphImportAnswer>("import/status", { job, wait: 15 }, drive),
  /** E29: how far the search copy of a folder's records got. */
  importRag: (drive: string, folder: string) =>
    adapterGraph<{ folder: string; rag: GraphImportRag }>("import/rag", { folder }, drive),
  /** E28b: how a file fits each structured source (graph administrators). */
  importInspect: (drive: string, file: GraphSampleFile) =>
    adapterGraph<GraphImportInspect>("import/inspect", sampleBody(file), drive, 120_000),
  /** E28b: a draft of a new source from a sample file. The local model reads
   *  its first rows (waiting its turn on the GPU); the draft has no cell value. */
  importLearn: (drive: string, file: GraphSampleFile) =>
    adapterGraph<GraphSourceDraft>("import/learn", sampleBody(file), drive, 660_000),
  /** The next profile version with the accepted draft as a new source:
   *  validated, not saved (saveProfile saves it). */
  importLearnApply: (drive: string, draft: GraphSourceDraft, name: string) =>
    adapterGraph<{ profile: GraphProfile; source: { id: string; label: GraphLabel } }>(
      "import/learn/apply",
      { draft, name },
      drive,
    ),
  /** The next profile version with other names of a source's columns
   *  ({column of the source: its name in the file}); not saved. */
  importAliasesApply: (drive: string, source: string, aliases: Record<string, string>) =>
    adapterGraph<{ profile: GraphProfile; changes: { column: string; alias: string }[] }>(
      "import/aliases/apply",
      { source, aliases },
      drive,
    ),
  /** Watchlist pilot: the caller's watched entities in this scope. */
  watchList: (drive: string) =>
    adapterGraph<{ items: GraphWatchItem[]; max_items: number; max_days: number }>(
      "watch/list",
      {},
      drive,
    ),
  watchAdd: (drive: string, entityId: string) =>
    adapterGraph<{ created: boolean; item: GraphWatchItem }>(
      "watch/add",
      { entity_id: entityId },
      drive,
    ),
  watchRemove: (drive: string, id: string) =>
    adapterGraph<{ removed: boolean }>("watch/remove", { id }, drive),
  /** What is new about each watched entity (purpose-bound, logged). */
  watchCheck: (drive: string) =>
    adapterGraph<{ items: GraphWatchCheck[]; documents: GraphDocuments }>("watch/check", {}, drive),
  /** Take over what the last check found. */
  watchSeen: (drive: string, id: string) =>
    adapterGraph<{ seen: boolean }>("watch/seen", { id }, drive),
};

/** A watched entity (adapter watch.py). */
export type GraphWatchItem = {
  id: string;
  entity_id: string;
  label: string;
  type: GraphEntityType;
  subtype: string;
  case_ref: string | null;
  created: number;
  expires: number;
  checked: number | null;
  seen: number | null;
  relations: number;
};

/** A relation of a watched entity that is new, or that more documents back. */
export type GraphWatchChange = {
  id: string;
  type: string;
  start: string | null;
  end: string | null;
  weak: boolean;
  documents: number;
  doc_ids: string[];
  /** Documents before (relations with new evidence only). */
  before?: number;
  other: { id: string | null; label: string | null; type: GraphEntityType | null };
};

export type GraphWatchCheck = GraphWatchItem & {
  new: GraphWatchChange[];
  more: GraphWatchChange[];
  /** Earlier relations the caller does not see now. */
  gone: number;
  truncated?: boolean;
  /** The entity is not visible in this scope now. */
  missing?: boolean;
};

/** A structured source of the profile (graph_service import/sources). */
export type GraphImportSource = {
  id: string;
  label: GraphLabel;
  title: string;
  mode: "delta" | "full";
  record_id: string[];
  columns: string[];
  /** Other names of its columns (an export renamed them), E28b. */
  aliases?: Record<string, string[]>;
  acl: boolean;
  /** Its records' free text also goes into the search (E29). */
  rag?: boolean;
};

/** A sample or export file sent to the box for inspection or learning. */
export type GraphSampleFile = { filename: string; contentB64: string; sheet?: string };

function sampleBody(file: GraphSampleFile): Record<string, unknown> {
  return { filename: file.filename, content_b64: file.contentB64, sheet: file.sheet || undefined };
}

/** How a file fits one structured source (graph_service source_learning.py). */
export type GraphImportFit = {
  id: string;
  label: GraphLabel;
  title: string;
  /** full: every column found; partial: only optional ones missing; none:
   *  a column the import needs is missing. */
  fit: "full" | "partial" | "none";
  matched: number;
  total: number;
  missing_required: string[];
  missing_optional: string[];
  /** Columns of the file the source does not read. */
  unused: string[];
  /** Columns found by another name. */
  aliased: string[];
};

export type GraphImportInspect = {
  tables: string[];
  sheet: string;
  header: string[];
  rows: number;
  sources: GraphImportFit[];
  /** The source the file fits best, if any fits. */
  best: string | null;
};

export const SOURCE_ROLES = [
  "record_id",
  "person",
  "birth_date",
  "birth_place",
  "mother_name",
  "id_number",
  "registry_number",
  "phone",
  "email",
  "address",
  "vehicle",
  "bank_account",
  "other_identifier",
  "start_date",
  "end_date",
  "relation_label",
  "deleted",
  "text",
  "ignore",
] as const;
export type GraphSourceRole = (typeof SOURCE_ROLES)[number];

/** One column of a learnt draft: what it is, and never a value of it. */
export type GraphDraftColumn = {
  column: string;
  role: GraphSourceRole;
  /** person: its role (a person subtype of the profile). */
  subtype: string;
  /** Properties, phone, e-mail, address: the person column they belong to. A
   *  vehicle, bank account or other identifier without one is linked to every
   *  person of the row. */
  of: string;
  /** phone, e-mail, address, identifiers: the relation linking the person to it. */
  relation?: string;
  kind: "empty" | "date" | "number" | "email" | "phone" | "text";
  /** Rows this column would mark deleted, were it the delete mark (a count). */
  deleted_rows?: number;
  source: "model" | "rule";
};

export type GraphDraftRelation = {
  type: string;
  from: string;
  to: string;
  start: string;
  end: string;
  label: string;
};

export type GraphSourceDraft = {
  header: string[];
  sheet: string;
  tables: string[];
  rows: number;
  columns: GraphDraftColumn[];
  relations: GraphDraftRelation[];
  name: string;
  model: "used" | "unused" | "off" | "failed";
  rag?: boolean;
};

export type GraphImportStats = {
  source: string;
  as_of: string;
  mode: "delta" | "full";
  rows: number;
  records: number;
  created: number;
  updated: number;
  unchanged: number;
  older: number;
  removed: number;
  problems: number;
  problem_rows: { row: number; reason: string }[];
  duplicates: number;
  /** Rows the source's delete mark took out (they are not in the records). */
  deleted_rows?: number;
  missing_columns: string[];
  unknown_codes: Record<string, string[]>;
  person_key: "on" | "off";
  person_keys: number;
  acl_nobody: number;
  protected: number;
  review_new?: number;
};

/** The search copy of a folder's records (adapter/record_rag.py). */
export type GraphImportRag = {
  state: "none" | "pending" | "running" | "done" | "failed";
  records?: number;
  written?: number;
  removed?: number;
  unchanged?: number;
  error?: string;
};

export type GraphImportAnswer = {
  import: {
    status: "queued" | "running" | "done" | "refused" | "failed";
    job?: string;
    stats?: GraphImportStats;
    error?: string;
    source_path?: string;
  };
  rag?: GraphImportRag;
};

/** A reprocessing run after a profile change (adapter/reprocess.py). */
export type GraphReprocessRun = {
  state: "idle" | "running" | "done" | "cancelled" | "failed";
  started_by?: string;
  profile?: string;
  path_prefix?: string | null;
  total?: number;
  done?: number;
  sent?: number;
  missing?: number;
  failed?: number;
  current?: string;
  error?: string | null;
};

/** Which profile the documents of this scope were extracted with, and how many
 *  synced files never reached the graph (a reprocessing run sends them first). */
export type GraphReprocessStatus = {
  current: string;
  counts: Record<string, number>;
  stale_total: number;
  /** Of stale_total: read without the language model during a long queue. */
  partial_total?: number;
  absent_total: number;
  can_start: boolean;
  source: "store" | "local" | "ws-fs";
  source_ready: boolean;
  run: GraphReprocessRun;
};

/** A rendered entity dossier: the file (base64) and its markdown source. */
export type GraphDossier = {
  name: string;
  format: string;
  content_type: string;
  size: number;
  text: string;
  content_b64: string;
};

/** An investigation spreadsheet: the file itself (download) or where it went
 *  (drive, the /ui/save reply), with the size of the rebuilt table. */
/** A queued person summaries task (BV 1.4 / 2.4): `summarised` of `people`. */
export type GraphInvestigationSummaries = {
  job_id: string;
  job_status: string;
  queue_position: number | null;
  people: number;
  summarised: number;
};

export type GraphInvestigationExport = {
  name: string;
  format: string;
  size: number;
  rows: number;
  truncated: boolean;
  levels: number;
  content_type?: string;
  content_b64?: string;
  transferred?: boolean;
  stored?: boolean;
  path?: string;
  reason?: string;
  download?: string;
};

/** One row of an investigation subgraph: its level (0: starting point) and path. */
export type GraphInvestigationRow = {
  id: string;
  level: number;
  name: string;
  role: string;
  path: string;
  also: string[];
};

/** An investigation as a subgraph, in the neighbourhood shape plus its rows. */
export type GraphInvestigationView = {
  nodes: GraphNode[];
  edges: GraphEdge[];
  documents: GraphDocuments;
  truncated: boolean;
  /** Over 300 nodes: the evidence without quotes (E26f). */
  compact?: boolean;
  rows: GraphInvestigationRow[];
  start: string;
  levels: number;
};
