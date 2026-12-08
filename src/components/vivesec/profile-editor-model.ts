// The domain profile editor's logic (E33), kept apart from the view: ids made
// from names, what a draft changes against the saved profile, which field a
// refusal of the box is about, and the identifier normalisations as the graph
// service applies them. Validation itself stays on the box (/profile/set).

import type {
  GraphEntityType,
  GraphIdentifierPattern,
  GraphLabel,
  GraphProfile,
  GraphRelationType,
  GraphStarter,
  GraphSubtype,
} from "@/lib/api/graph.functions";

export const LANGS = ["en", "hu", "da", "de"] as const;
export type LangCode = (typeof LANGS)[number];
export const ENTITY_TYPES: GraphEntityType[] = [
  "person",
  "organization",
  "place",
  "identifier",
  "event",
  "object",
];
/** Built into every profile, never edited (graph_service BUILTIN_RELATIONS). */
export const BUILTIN_RELATIONS = new Set(["RELATED_TO", "CO_MENTIONED"]);
/** Place kinds that may sit inside another (domain_profile SCOPED_TYPES). */
export const SCOPED_TYPES: GraphEntityType[] = ["place", "organization"];
export const NORMALIZERS = [
  "none",
  "digits",
  "upper",
  "lower",
  "nospace_upper",
  "phone_hu",
  "bank_account_hu",
];
export const CO_WINDOWS = ["sentence", "paragraph", "document"];
/** E34: the analyst planner's example slots (domain_profile PLANNER_EXAMPLE_KEYS). */
export const PLANNER_EXAMPLE_KEYS = [
  "find_pattern",
  "person_chain",
  "count_entity",
  "count_other",
  "count_period",
  "sequence",
  "relation_words",
  "identifier_chain",
  "kind_words",
  "two_part",
  "investigate_chain",
  "investigate_people",
  "investigate_levels",
] as const;

const LOWER_ID = /^[a-z][a-z0-9_]{0,40}$/;
const UPPER_ID = /^[A-Z][A-Z0-9_]{1,40}$/;

/** "Production line" -> "production_line"; accents dropped, at most 41 characters. */
function slug(text: string): string {
  return text
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .replace(/^[0-9_]+/, "")
    .slice(0, 36);
}

/** A free id from a name: lowercase for kinds, patterns and questions, UPPER
 *  for relation types; "_2", "_3"... when taken. */
export function makeId(name: string, taken: Iterable<string>, upper = false): string {
  const used = new Set([...taken].map((t) => t.toLowerCase()));
  const base = slug(name) || (upper ? "relation" : "kind");
  let id = base;
  for (let n = 2; used.has(id); n += 1) id = `${base}_${n}`;
  return upper ? id.toUpperCase() : id;
}

export function idValid(id: string, upper = false): boolean {
  return (upper ? UPPER_ID : LOWER_ID).test(id);
}

/** The languages a text lacks; English first when it is missing. */
export function missingLangs(label: GraphLabel | undefined): LangCode[] {
  return LANGS.filter((l) => !(label?.[l] ?? "").trim());
}

/** Empty translations left out, as the box stores them. The text itself is kept
 *  as written: a question's template ends in a space the name follows. */
export function cleanLabel(label: GraphLabel | undefined): GraphLabel {
  const out: GraphLabel = {};
  for (const l of LANGS) {
    const text = label?.[l] ?? "";
    if (text.trim()) out[l] = text;
  }
  return out;
}

/** JSON with sorted keys: two profiles compare equal whatever their key order. */
export function stable(value: unknown): string {
  return JSON.stringify(value, (_key, v: unknown) =>
    v && typeof v === "object" && !Array.isArray(v)
      ? Object.fromEntries(
          Object.entries(v as Record<string, unknown>).sort(([a], [b]) => a.localeCompare(b)),
        )
      : v,
  );
}

/** The draft as the box takes it: one version above the saved profile, labels
 *  without empty translations, an empty `ui` part left out. Every other key
 *  (structured sources, table mappings, protected principals...) is kept. */
export function toPayload(draft: GraphProfile, saved: GraphProfile): GraphProfile {
  const out: GraphProfile = {
    ...draft,
    version: saved.version + 1,
    name: cleanLabel(draft.name),
    entity_subtypes: draft.entity_subtypes.map((s) => {
      const item: GraphSubtype = { ...s, label: cleanLabel(s.label) };
      if (!item.within?.length) delete item.within;
      return item;
    }),
    relation_types: draft.relation_types.map((r) =>
      BUILTIN_RELATIONS.has(r.id)
        ? r
        : { ...r, label: cleanLabel(r.label), synonyms: r.synonyms.filter((x) => x.trim()) },
    ),
    identifier_patterns: (draft.identifier_patterns ?? []).map((p) => ({
      ...p,
      label: cleanLabel(p.label),
    })),
  };
  // The carried extraction version is the box's to decide.
  delete out.extraction_version;
  delete out.extraction_rules;
  const ui = draft.ui;
  if (ui) {
    const next: NonNullable<GraphProfile["ui"]> = {};
    for (const key of ["graph_label", "copresence_hint", "protected_hint"] as const) {
      const text = cleanLabel(ui[key]);
      if (Object.keys(text).length) next[key] = text;
    }
    if (ui.starters) {
      next.starters = ui.starters.map((s) => {
        const item: GraphStarter = {
          ...s,
          label: cleanLabel(s.label),
          template: cleanLabel(s.template),
        };
        if (!item.subject) delete item.subject;
        return item;
      });
    }
    if (typeof ui.rank_starters === "boolean") next.rank_starters = ui.rank_starters;
    if (ui.copresence_subtypes) next.copresence_subtypes = [...ui.copresence_subtypes];
    if (ui.planner_examples) {
      const examples: Record<string, string> = {};
      for (const key of PLANNER_EXAMPLE_KEYS) {
        const text = (ui.planner_examples[key] ?? "").replace(/\s+/g, " ").trim();
        if (text) examples[key] = text;
      }
      next.planner_examples = examples;
    }
    out.ui = next;
  }
  return out;
}

/** One line of the summary before saving: an English text with {placeholders},
 *  translated by the view. */
export type Change = { text: string; values?: Record<string, string | number> };

function byId<T extends { id: string }>(items: T[] | undefined): Map<string, T> {
  return new Map((items ?? []).map((x) => [x.id, x]));
}

function name(label: GraphLabel | undefined, code: LangCode, fallback: string): string {
  return label?.[code] || label?.en || fallback;
}

function listChanges<T extends { id: string; label: GraphLabel }>(
  before: T[] | undefined,
  after: T[] | undefined,
  code: LangCode,
  texts: { added: string; removed: string; changed: string },
  skip: (item: T) => boolean = () => false,
): Change[] {
  const old = byId(before);
  const now = byId(after);
  const out: Change[] = [];
  for (const [id, item] of now) {
    if (skip(item)) continue;
    const was = old.get(id);
    const n = name(item.label, code, id);
    if (!was) out.push({ text: texts.added, values: { name: n } });
    else if (stable(was) !== stable(item)) out.push({ text: texts.changed, values: { name: n } });
  }
  for (const [id, item] of old) {
    if (!skip(item) && !now.has(id))
      out.push({ text: texts.removed, values: { name: name(item.label, code, id) } });
  }
  return out;
}

/** What saving `next` would change against `saved`, in the order the editor shows it. */
export function changes(saved: GraphProfile, next: GraphProfile, code: LangCode): Change[] {
  const out: Change[] = [];
  if (saved.id !== next.id)
    out.push({
      text: "Industry template: {from} → {to}",
      values: { from: name(saved.name, code, saved.id), to: name(next.name, code, next.id) },
    });
  else if (stable(cleanLabel(saved.name)) !== stable(next.name))
    out.push({ text: "Name of the profile" });
  if ((saved.description ?? "") !== (next.description ?? ""))
    out.push({ text: "Description of the profile" });
  out.push(
    ...listChanges(saved.entity_subtypes, next.entity_subtypes, code, {
      added: "New entity kind: {name}",
      removed: "Entity kind removed: {name}",
      changed: "Entity kind changed: {name}",
    }),
    ...listChanges(
      saved.relation_types,
      next.relation_types,
      code,
      {
        added: "New relation type: {name}",
        removed: "Relation type removed: {name}",
        changed: "Relation type changed: {name}",
      },
      (r) => BUILTIN_RELATIONS.has(r.id),
    ),
    ...listChanges(saved.identifier_patterns, next.identifier_patterns, code, {
      added: "New identifier pattern: {name}",
      removed: "Identifier pattern removed: {name}",
      changed: "Identifier pattern changed: {name}",
    }),
  );
  const ui0 = saved.ui ?? {};
  const ui1 = next.ui ?? {};
  if (stable(ui0.graph_label ?? {}) !== stable(ui1.graph_label ?? {}))
    out.push({ text: "Name of the relationship view" });
  const starterChanges = listChanges(ui0.starters, ui1.starters, code, {
    added: "New typical question: {name}",
    removed: "Typical question removed: {name}",
    changed: "Typical question changed: {name}",
  });
  out.push(...starterChanges);
  const order = (s?: GraphStarter[]) => (s ?? []).map((x) => x.id).join(",");
  if (!starterChanges.length && order(ui0.starters) !== order(ui1.starters))
    out.push({ text: "Order of the typical questions" });
  if (Boolean(ui0.rank_starters) !== Boolean(ui1.rank_starters))
    out.push({ text: "Typical questions ordered by the data behind them" });
  if (
    stable(ui0.copresence_hint ?? {}) !== stable(ui1.copresence_hint ?? {}) ||
    stable(ui0.protected_hint ?? {}) !== stable(ui1.protected_hint ?? {})
  )
    out.push({ text: "Hints of the suggested questions" });
  if (stable(ui0.copresence_subtypes ?? []) !== stable(ui1.copresence_subtypes ?? []))
    out.push({ text: "Kinds offered the same-place question" });
  if (stable(ui0.planner_examples ?? {}) !== stable(ui1.planner_examples ?? {}))
    out.push({ text: "Examples of the question planner" });
  for (const [key, text] of [
    ["resolution", "Rules for merging the same entity"],
    ["cooccurrence", "Mentioned together: window and limit"],
    ["structured_sources", "Structured sources"],
    ["table_mappings", "Table layouts"],
    ["protected_principals", "Who sees protected data"],
  ] as const) {
    if (stable(saved[key] ?? null) !== stable(next[key] ?? null)) out.push({ text });
  }
  return out;
}

/** What a switch to `template` drops from the saved profile. */
export function removedBySwitch(saved: GraphProfile, template: GraphProfile, code: LangCode) {
  const kinds = byId(template.entity_subtypes);
  const rels = byId(template.relation_types);
  const sources = new Set(
    ((template.structured_sources as { id: string }[] | undefined) ?? []).map((s) => s.id),
  );
  return {
    kinds: saved.entity_subtypes
      .filter((s) => !kinds.has(s.id))
      .map((s) => name(s.label, code, s.id)),
    relations: saved.relation_types
      .filter((r) => !BUILTIN_RELATIONS.has(r.id) && !rels.has(r.id))
      .map((r) => name(r.label, code, r.id)),
    sources: ((saved.structured_sources as { id: string; title?: string }[] | undefined) ?? [])
      .filter((s) => !sources.has(s.id))
      .map((s) => s.title || s.id),
  };
}

/** Where the box's refusal points: the list, the item index and the field. */
export type FieldPath = { list?: string; index?: number; field: string };

export function parseField(path: string | undefined): FieldPath | null {
  if (!path) return null;
  const m = /^(ui\.starters|[a-z_]+)(?:\[(\d+)\])?(?:\.(.+))?$/.exec(path);
  if (!m) return { field: path };
  return m[2] !== undefined
    ? { list: m[1], index: Number(m[2]), field: m[3] ?? "" }
    : { field: m[3] ? `${m[1]}.${m[3]}` : m[1] };
}

/** The editor's own wording for a refused field, by what the field is. */
export function fieldMessage(field: string, status: number): string {
  if (status === 409 || field === "version")
    return "Someone saved the profile meanwhile. Reload it and make your changes again.";
  if (field.startsWith("ui.planner_examples")) return "One line of at most 600 characters.";
  if (field === "ui.copresence_subtypes" || field.split(".").pop() === "subject")
    return "Only entity types or kinds of this profile.";
  const last = field.split(".").pop() ?? field;
  if (last === "label" || last === "name" || last === "template" || /_hint$|graph_label/.test(last))
    return "An English text is required (at most 300 characters in the questions).";
  if (last === "id") return "The id must be unique: small letters, digits and _ only.";
  if (last === "from" || last === "to") return "Choose at least one kind.";
  if (last === "needs") return "Only relation types of this profile (at most 5).";
  if (last === "regex") return "The pattern is not a valid regular expression.";
  if (last === "subtype") return "Choose an identifier kind of this profile.";
  if (last === "within") return "Only other place or organisation kinds.";
  if (last === "type") return "Choose a base type.";
  if (/subtypes$/.test(last)) return "A kind this relation names is missing from the profile.";
  return "The box did not accept this value.";
}

/** domain_profile.normalize_value, for the live test of a pattern. */
export function normalizeValue(value: string, how: string): string {
  if (how === "digits") return value.replace(/\D/g, "");
  if (how === "upper") return value.toUpperCase();
  if (how === "lower") return value.toLowerCase();
  if (how === "nospace_upper") return value.replace(/\s+/g, "").toUpperCase();
  if (how === "phone_hu") {
    let digits = value.replace(/\D/g, "");
    if (digits.startsWith("06")) digits = `36${digits.slice(2)}`;
    return `+${digits}`;
  }
  if (how === "bank_account_hu") {
    const compact = value.replace(/\s+/g, "").toUpperCase();
    let digits = compact.replace(/\D/g, "");
    if (compact.startsWith("HU")) digits = digits.slice(2);
    if (digits.length === 24 && digits.endsWith("00000000")) digits = digits.slice(0, 16);
    return digits;
  }
  return value;
}

/** What a pattern finds in an example, as far as the browser reads the
 *  expression (Python's own syntax may go further; the box decides on save). */
export function testPattern(
  regex: string,
  example: string,
  how: string,
): { ok: true; found: { text: string; value: string }[] } | { ok: false } {
  let re: RegExp;
  try {
    re = new RegExp(regex, "g");
  } catch {
    return { ok: false };
  }
  const found: { text: string; value: string }[] = [];
  for (const m of example.matchAll(re)) {
    if (!m[0]) break;
    found.push({ text: m[0], value: normalizeValue(m[0], how) });
    if (found.length >= 10) break;
  }
  return { ok: true, found };
}

/** Where an entity kind is still used, so removing it is not a surprise. */
export function usesOfKind(profile: GraphProfile, id: string): string[] {
  const out: string[] = [];
  for (const p of profile.identifier_patterns ?? []) if (p.subtype === id) out.push(p.id);
  for (const s of profile.entity_subtypes) if (s.within?.includes(id)) out.push(s.id);
  for (const r of profile.relation_types)
    if (r.from_subtypes?.includes(id) || r.to_subtypes?.includes(id)) out.push(r.id);
  for (const s of profile.ui?.starters ?? []) if (s.subject === id) out.push(s.id);
  if (profile.ui?.copresence_subtypes?.includes(id)) out.push("ui.copresence_subtypes");
  return out;
}

export function blankLabel(): GraphLabel {
  return { en: "", hu: "", da: "", de: "" };
}

export function newSubtype(taken: string[]): GraphSubtype {
  return { id: makeId("", taken), type: "person", label: blankLabel() };
}

export function newRelation(taken: string[]): GraphRelationType {
  return {
    id: makeId("", taken, true),
    label: blankLabel(),
    from: ["person"],
    to: ["person"],
    synonyms: [],
    symmetric: false,
    presence: false,
    holding: false,
  };
}

export function newPattern(taken: string[], subtype: string): GraphIdentifierPattern {
  return { id: makeId("", taken), subtype, label: blankLabel(), regex: "", normalize: "none" };
}

export function newStarter(taken: string[]): GraphStarter {
  return { id: makeId("", taken), label: blankLabel(), template: blankLabel(), needs: [] };
}
