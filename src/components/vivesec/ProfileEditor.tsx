// The domain profile editor (E33): what a graph administrator of the customer
// changes without writing JSON -- the industry template, the profile's name,
// its entity kinds, relation types and identifier patterns, and what the UI
// shows (the view's name, the typical questions, the hints). Nothing is saved
// until the summary: the box validates the draft (/profile/set dry_run), says
// whether documents must be read again, and a refused field is marked where it
// is. Every save is a new version. The rest of the profile (structured sources,
// table layouts, merge rules) is kept, editable under "Advanced".

import { useEffect, useMemo, useState, type ReactNode } from "react";
import {
  ArrowDown,
  ArrowUp,
  ChevronDown,
  ChevronRight,
  Loader2,
  Plus,
  Trash2,
  TriangleAlert,
  X,
} from "lucide-react";

import {
  graphApi,
  type GraphEntityType,
  type GraphIdentifierPattern,
  type GraphLabel,
  type GraphProfile,
  type GraphProfileTemplate,
  type GraphProfileUi,
  type GraphSubtype,
} from "@/lib/api/graph.functions";
import { AdapterGraphError } from "@/lib/rag/adapter-client";
import { ACCENT, ON_ACCENT } from "./brand";
import { TYPE_COLOR, TYPE_NAME } from "./graph-style";
import { useLang } from "./i18n";
import {
  BUILTIN_RELATIONS,
  CO_WINDOWS,
  ENTITY_TYPES,
  LANGS,
  NORMALIZERS,
  PLANNER_EXAMPLE_KEYS,
  SCOPED_TYPES,
  changes,
  fieldMessage,
  idValid,
  makeId,
  missingLangs,
  newPattern,
  newRelation,
  newStarter,
  newSubtype,
  parseField,
  removedBySwitch,
  stable,
  testPattern,
  toPayload,
  usesOfKind,
  type Change,
  type FieldPath,
  type LangCode,
} from "./profile-editor-model";

const PANEL = "var(--surface-3)";
const input =
  "w-full rounded-md border border-ink/15 bg-ink/5 px-2 py-1 text-[11px] text-ink outline-none focus:border-brand-soft";
const button =
  "inline-flex items-center gap-1.5 rounded-full border border-ink/15 px-3 py-1 text-xs hover:bg-ink/10 disabled:opacity-40";
const iconButton = "rounded-md p-1 text-ink/50 hover:bg-ink/10 hover:text-ink disabled:opacity-30";

const NORMALIZE_TEXT: Record<string, string> = {
  none: "As written",
  digits: "Digits only",
  upper: "Capital letters",
  lower: "Small letters",
  nospace_upper: "Capitals without spaces",
  phone_hu: "Hungarian phone number (+36…)",
  bank_account_hu: "Hungarian bank account (domestic or HU IBAN)",
};
const WINDOW_TEXT: Record<string, string> = {
  sentence: "Same sentence",
  paragraph: "Same paragraph",
  document: "Same document",
};
const LANG_NAME: Record<LangCode, string> = { en: "EN", hu: "HU", da: "DA", de: "DE" };

function fill(text: string, values: Record<string, string | number> = {}): string {
  return text.replace(/\{(\w+)\}/g, (all, key: string) =>
    key in values ? String(values[key]) : all,
  );
}

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

type Refusal = { path: FieldPath | null; status: number; message: string };
type Review = { changes: Change[]; reprocess: boolean; payload: GraphProfile };
type Switch = { template: GraphProfile; removed: ReturnType<typeof removedBySwitch> };
/** Items added in this draft: their id still follows the English name. */
type Fresh = Record<string, Set<string>>;

const ADVANCED_FIELDS = [
  "resolution",
  "cooccurrence",
  "structured_sources",
  "table_mappings",
  "protected_principals",
];

export function ProfileEditor({
  drive,
  profile,
  templates,
  code,
  onSaved,
  onOpenProcessing,
}: {
  drive: string;
  profile: GraphProfile;
  templates: GraphProfileTemplate[];
  code: LangCode;
  onSaved: () => Promise<void>;
  onOpenProcessing: () => void;
}) {
  const { tm } = useLang();
  const [draft, setDraft] = useState<GraphProfile>(() => clone(profile));
  const [fresh, setFresh] = useState<Fresh>({});
  const [openItem, setOpenItem] = useState<string | null>(null);
  const [advanced, setAdvanced] = useState(false);
  const [refusal, setRefusal] = useState<Refusal | null>(null);
  const [review, setReview] = useState<Review | null>(null);
  const [switching, setSwitching] = useState<Switch | null>(null);
  const [templateId, setTemplateId] = useState(profile.id);
  const [busy, setBusy] = useState<"check" | "save" | "template" | null>(null);
  const [saved, setSaved] = useState<{ version: number; reprocess: boolean } | null>(null);
  const [failed, setFailed] = useState<string | null>(null);

  // Another save (suggestions, a source learnt) brings a new version: start over from it.
  useEffect(() => {
    setDraft(clone(profile));
    setFresh({});
    setRefusal(null);
    setReview(null);
    setTemplateId(profile.id);
  }, [profile]);

  const dirty = useMemo(
    () => stable(toPayload(draft, profile)) !== stable(toPayload(clone(profile), profile)),
    [draft, profile],
  );
  const name = (l: GraphLabel | undefined, fallback: string) => l?.[code] || l?.en || fallback;

  function update(change: (d: GraphProfile) => void) {
    // Computed here, not in a state updater: a change may also mark a new item
    // or open one (side effects an updater must not have).
    const next = clone(draft);
    change(next);
    setDraft(next);
    setReview(null);
    setSaved(null);
  }

  /** The message at a field the box refused, in the editor's own words. */
  function errorAt(list: string | undefined, index: number | undefined, field: string) {
    const p = refusal?.path;
    if (!refusal || !p) return null;
    if (p.list !== list || p.index !== index) return null;
    if (field && p.field !== field && !p.field.startsWith(`${field}.`)) return null;
    return tm(fieldMessage(p.field, refusal.status));
  }

  function refused(err: unknown) {
    if (err instanceof AdapterGraphError && (err.status === 400 || err.status === 409)) {
      const path = parseField(err.field ?? (err.status === 409 ? "version" : undefined));
      setRefusal({ path, status: err.status, message: err.message });
      if (path?.list && path.index !== undefined) setOpenItem(`${path.list}:${path.index}`);
      const top = path?.list ?? path?.field.split(".")[0] ?? "";
      if (
        ADVANCED_FIELDS.includes(top) ||
        path?.field.startsWith("ui.planner_examples") ||
        (path?.list === "relation_types" && /subtypes/.test(path.field))
      )
        setAdvanced(true);
      setFailed(null);
    } else {
      setFailed(tm("The request failed."));
    }
  }

  async function check() {
    const payload = toPayload(draft, profile);
    setBusy("check");
    setRefusal(null);
    setFailed(null);
    try {
      const res = await graphApi.saveProfile(drive, payload, true);
      setReview({
        changes: changes(profile, payload, code),
        reprocess: res.reprocess_required,
        payload,
      });
    } catch (err) {
      refused(err);
    } finally {
      setBusy(null);
    }
  }

  async function save() {
    if (!review) return;
    setBusy("save");
    setFailed(null);
    try {
      const res = await graphApi.saveProfile(drive, review.payload);
      setSaved({ version: res.profile.version, reprocess: res.reprocess_required });
      setReview(null);
      await onSaved();
    } catch (err) {
      setReview(null);
      refused(err);
    } finally {
      setBusy(null);
    }
  }

  async function chooseTemplate() {
    setBusy("template");
    setFailed(null);
    try {
      const res = await graphApi.profileTemplate(drive, templateId);
      setSwitching({ template: res.profile, removed: removedBySwitch(profile, res.profile, code) });
    } catch {
      setFailed(tm("The request failed."));
    } finally {
      setBusy(null);
    }
  }

  function applySwitch() {
    if (!switching) return;
    setDraft(clone(switching.template));
    setFresh({});
    setRefusal(null);
    setReview(null);
    setSaved(null);
    setSwitching(null);
  }

  // -- ids of new items follow their English name until saved ---------------------
  function isFresh(list: string, id: string) {
    return fresh[list]?.has(id) ?? false;
  }
  function markFresh(list: string, id: string, old?: string) {
    setFresh((current) => {
      const set = new Set(current[list] ?? []);
      if (old) set.delete(old);
      set.add(id);
      return { ...current, [list]: set };
    });
  }

  const subtypes = draft.entity_subtypes;
  const relations = draft.relation_types;
  const patterns = draft.identifier_patterns ?? [];
  const ui: GraphProfileUi = draft.ui ?? {};
  const starters = ui.starters ?? [];
  const customRelations = relations
    .map((r, index) => ({ r, index }))
    .filter(({ r }) => !BUILTIN_RELATIONS.has(r.id));
  const identifierKinds = subtypes.filter((s) => s.type === "identifier");
  const unplaced = refusal && (!refusal.path || !visibleField(refusal.path, advanced));

  return (
    <div className="space-y-3">
      {saved && (
        <div
          className="rounded-lg border border-ink/15 px-3 py-2 text-xs"
          style={{ backgroundColor: PANEL }}
        >
          <div>
            {fill(
              tm(
                saved.reprocess
                  ? "Saved as version {v}. The documents must be read again with it."
                  : "Saved as version {v}. No reprocessing is needed.",
              ),
              { v: saved.version },
            )}
          </div>
          {saved.reprocess && (
            <button className={`${button} mt-2`} onClick={onOpenProcessing}>
              {tm("Open the Processing tab")}
            </button>
          )}
        </div>
      )}
      {failed && <Alert text={failed} />}
      {refusal && (
        <Alert
          text={
            unplaced
              ? tm(fieldMessage(refusal.path?.field ?? "", refusal.status))
              : tm("The box did not accept the profile. The field at fault is marked below.")
          }
          detail={refusal.message}
          detailLabel={tm("Details")}
        />
      )}

      <Fold title={tm("Industry template")} defaultOpen>
        <p className="mb-2 text-[11px] text-ink/60">
          {tm(
            "A template replaces the whole profile with the kinds, relations and questions of an industry. Switching makes every document be read again.",
          )}
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={templateId}
            onChange={(e) => setTemplateId(e.target.value)}
            className={`${input} max-w-xs`}
            aria-label={tm("Industry template")}
          >
            {templates.map((t) => (
              <option key={t.id} value={t.id}>
                {t.id === profile.id
                  ? fill(tm("{name} (current)"), { name: name(t.name, t.id) })
                  : name(t.name, t.id)}
              </option>
            ))}
          </select>
          <button className={button} disabled={busy !== null} onClick={() => void chooseTemplate()}>
            {busy === "template" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            {tm(
              templateId === profile.id
                ? "Start again from the template"
                : "Switch to this template",
            )}
          </button>
        </div>
      </Fold>

      <Fold title={tm("Basic data")} defaultOpen>
        <FieldLabel text={tm("Name")} />
        <LangFields
          value={draft.name}
          onChange={(v) => update((d) => (d.name = v))}
          error={errorAt(undefined, undefined, "name")}
        />
        <FieldLabel text={tm("Description")} />
        <textarea
          value={draft.description ?? ""}
          onChange={(e) => update((d) => (d.description = e.target.value))}
          rows={2}
          className={input}
        />
        <div className="mt-1 text-[10px] text-ink/40">
          {draft.id} · {fill(tm("Next version: {v}"), { v: profile.version + 1 })}
        </div>
      </Fold>

      <Fold title={tm("Entity kinds")} count={subtypes.length} defaultOpen>
        <div className="space-y-1">
          {subtypes.map((s, index) => {
            const key = `entity_subtypes:${index}`;
            const uses = usesOfKind(draft, s.id).filter((u) => u !== s.id);
            const error = errorAt("entity_subtypes", index, "");
            return (
              <ItemRow
                key={key}
                open={openItem === key}
                onToggle={() => setOpenItem(openItem === key ? null : key)}
                error={Boolean(error)}
                title={
                  <>
                    <span
                      className="mr-1.5 inline-block h-2 w-2 rounded-full"
                      style={{ backgroundColor: TYPE_COLOR[s.type] }}
                    />
                    {name(s.label, "") || tm("(no name yet)")}
                    <span className="ml-2 text-[10px] text-ink/40">{tm(TYPE_NAME[s.type])}</span>
                  </>
                }
                missing={missingLangs(s.label)}
                onDelete={() =>
                  update((d) => {
                    d.entity_subtypes.splice(index, 1);
                  })
                }
                deleteBlocked={
                  uses.length ? fill(tm("Still used by: {ids}"), { ids: uses.join(", ") }) : null
                }
              >
                <FieldLabel text={tm("Name")} />
                <LangFields
                  value={s.label}
                  error={errorAt("entity_subtypes", index, "label")}
                  onChange={(v) =>
                    update((d) => {
                      const item = d.entity_subtypes[index];
                      item.label = v;
                      if (isFresh("entity_subtypes", item.id)) {
                        const taken = d.entity_subtypes
                          .filter((_, i) => i !== index)
                          .map((x) => x.id);
                        const id = makeId(v.en ?? "", taken);
                        markFresh("entity_subtypes", id, item.id);
                        item.id = id;
                      }
                    })
                  }
                />
                <div className="mt-2 grid gap-2 md:grid-cols-2">
                  <div>
                    <FieldLabel text={tm("Base type")} />
                    <select
                      value={s.type}
                      onChange={(e) =>
                        update((d) => {
                          const item = d.entity_subtypes[index];
                          item.type = e.target.value as GraphEntityType;
                          if (!SCOPED_TYPES.includes(item.type)) delete item.within;
                        })
                      }
                      className={input}
                    >
                      {ENTITY_TYPES.map((t) => (
                        <option key={t} value={t}>
                          {tm(TYPE_NAME[t])}
                        </option>
                      ))}
                    </select>
                    <FieldError text={errorAt("entity_subtypes", index, "type")} />
                  </div>
                  <IdField
                    value={s.id}
                    editable={isFresh("entity_subtypes", s.id)}
                    taken={subtypes.filter((_, i) => i !== index).map((x) => x.id)}
                    error={errorAt("entity_subtypes", index, "id")}
                    onChange={(id) =>
                      update((d) => {
                        markFresh("entity_subtypes", id, d.entity_subtypes[index].id);
                        d.entity_subtypes[index].id = id;
                      })
                    }
                  />
                </div>
                {SCOPED_TYPES.includes(s.type) && (
                  <div className="mt-2">
                    <FieldLabel
                      text={tm("Only inside (optional): known only within one of these")}
                    />
                    <Chips
                      options={subtypes
                        .filter((x) => x.id !== s.id && SCOPED_TYPES.includes(x.type))
                        .map((x) => ({ value: x.id, label: name(x.label, x.id) }))}
                      value={s.within ?? []}
                      onChange={(v) =>
                        update((d) => {
                          d.entity_subtypes[index].within = v;
                        })
                      }
                    />
                    <FieldError text={errorAt("entity_subtypes", index, "within")} />
                  </div>
                )}
                {s.structured_only && (
                  <Kept text={tm("Only structured imports produce it; kept as it is.")} />
                )}
              </ItemRow>
            );
          })}
        </div>
        <button
          className={`${button} mt-2`}
          onClick={() =>
            update((d) => {
              const item = newSubtype(d.entity_subtypes.map((x) => x.id));
              d.entity_subtypes.push(item);
              markFresh("entity_subtypes", item.id);
              setOpenItem(`entity_subtypes:${d.entity_subtypes.length - 1}`);
            })
          }
        >
          <Plus className="h-3.5 w-3.5" />
          {tm("Add an entity kind")}
        </button>
      </Fold>

      <Fold title={tm("Relation types")} count={customRelations.length} defaultOpen>
        <div className="space-y-1">
          {customRelations.map(({ r, index }) => {
            const key = `relation_types:${index}`;
            const error = errorAt("relation_types", index, "");
            const rare = [
              r.holding && tm("Holding (who has what)"),
              r.protected && tm("Protected"),
              r.structured_only && tm("Structured imports only"),
              (r.from_subtypes?.length || r.to_subtypes?.length) && tm("Kinds at each end"),
            ].filter((x): x is string => Boolean(x));
            return (
              <ItemRow
                key={key}
                open={openItem === key}
                onToggle={() => setOpenItem(openItem === key ? null : key)}
                error={Boolean(error)}
                title={
                  <>
                    {name(r.label, "") || tm("(no name yet)")}
                    <span className="ml-2 text-[10px] text-ink/40">
                      {r.from.map((t) => tm(TYPE_NAME[t])).join("/")} →{" "}
                      {r.to.map((t) => tm(TYPE_NAME[t])).join("/")}
                    </span>
                  </>
                }
                missing={missingLangs(r.label)}
                onDelete={() =>
                  update((d) => {
                    const id = d.relation_types[index].id;
                    d.relation_types.splice(index, 1);
                    // A question cannot need a type that is gone.
                    for (const s of d.ui?.starters ?? []) s.needs = s.needs.filter((n) => n !== id);
                  })
                }
              >
                <FieldLabel text={tm("Name")} />
                <LangFields
                  value={r.label}
                  error={errorAt("relation_types", index, "label")}
                  onChange={(v) =>
                    update((d) => {
                      const item = d.relation_types[index];
                      item.label = v;
                      if (isFresh("relation_types", item.id)) {
                        const taken = d.relation_types
                          .filter((_, i) => i !== index)
                          .map((x) => x.id);
                        const id = makeId(v.en ?? "", taken, true);
                        markFresh("relation_types", id, item.id);
                        for (const s of d.ui?.starters ?? [])
                          s.needs = s.needs.map((n) => (n === item.id ? id : n));
                        item.id = id;
                      }
                    })
                  }
                />
                <div className="mt-2 grid gap-2 md:grid-cols-2">
                  <div>
                    <FieldLabel text={tm("From")} />
                    <Chips
                      options={ENTITY_TYPES.map((t) => ({ value: t, label: tm(TYPE_NAME[t]) }))}
                      value={r.from}
                      onChange={(v) =>
                        update((d) => {
                          d.relation_types[index].from = v as GraphEntityType[];
                        })
                      }
                    />
                    <FieldError text={errorAt("relation_types", index, "from")} />
                  </div>
                  <div>
                    <FieldLabel text={tm("To")} />
                    <Chips
                      options={ENTITY_TYPES.map((t) => ({ value: t, label: tm(TYPE_NAME[t]) }))}
                      value={r.to}
                      onChange={(v) =>
                        update((d) => {
                          d.relation_types[index].to = v as GraphEntityType[];
                        })
                      }
                    />
                    <FieldError text={errorAt("relation_types", index, "to")} />
                  </div>
                </div>
                <div className="mt-2">
                  <FieldLabel text={tm("Words the documents use for it (Enter adds one)")} />
                  <TagInput
                    value={r.synonyms}
                    onChange={(v) =>
                      update((d) => {
                        d.relation_types[index].synonyms = v;
                      })
                    }
                    placeholder={tm("e.g. visited, supplies")}
                  />
                </div>
                <div className="mt-2 flex flex-wrap gap-4">
                  <Toggle
                    checked={Boolean(r.symmetric)}
                    label={tm("Both ways (A–B is the same as B–A)")}
                    onChange={(v) =>
                      update((d) => {
                        d.relation_types[index].symmetric = v;
                      })
                    }
                  />
                  <Toggle
                    checked={Boolean(r.presence)}
                    label={tm("Being somewhere for a time (from–to dates)")}
                    onChange={(v) =>
                      update((d) => {
                        d.relation_types[index].presence = v;
                      })
                    }
                  />
                </div>
                <div className="mt-2 grid gap-2 md:grid-cols-2">
                  <IdField
                    value={r.id}
                    upper
                    editable={isFresh("relation_types", r.id)}
                    taken={relations.filter((_, i) => i !== index).map((x) => x.id)}
                    error={errorAt("relation_types", index, "id")}
                    onChange={(id) =>
                      update((d) => {
                        const old = d.relation_types[index].id;
                        markFresh("relation_types", id, old);
                        for (const s of d.ui?.starters ?? [])
                          s.needs = s.needs.map((n) => (n === old ? id : n));
                        d.relation_types[index].id = id;
                      })
                    }
                  />
                </div>
                {rare.length > 0 && (
                  <Kept
                    text={fill(tm("Kept as it is (Advanced): {settings}"), {
                      settings: rare.join(", "),
                    })}
                  />
                )}
                <FieldError text={/subtypes/.test(refusal?.path?.field ?? "") ? error : null} />
              </ItemRow>
            );
          })}
        </div>
        <button
          className={`${button} mt-2`}
          onClick={() =>
            update((d) => {
              const item = newRelation(d.relation_types.map((x) => x.id));
              d.relation_types.push(item);
              markFresh("relation_types", item.id);
              setOpenItem(`relation_types:${d.relation_types.length - 1}`);
            })
          }
        >
          <Plus className="h-3.5 w-3.5" />
          {tm("Add a relation type")}
        </button>
      </Fold>

      <Fold title={tm("Identifier patterns")} count={patterns.length} defaultOpen>
        {identifierKinds.length === 0 && (
          <p className="text-[11px] text-ink/60">
            {tm("Add an entity kind with the base type Identifier first.")}
          </p>
        )}
        <div className="space-y-1">
          {patterns.map((p, index) => {
            const key = `identifier_patterns:${index}`;
            return (
              <ItemRow
                key={key}
                open={openItem === key}
                onToggle={() => setOpenItem(openItem === key ? null : key)}
                error={Boolean(errorAt("identifier_patterns", index, ""))}
                title={
                  <>
                    {name(p.label, "") || tm("(no name yet)")}
                    <span className="ml-2 font-mono text-[10px] text-ink/40">{p.regex}</span>
                  </>
                }
                missing={missingLangs(p.label)}
                onDelete={() =>
                  update((d) => {
                    d.identifier_patterns?.splice(index, 1);
                  })
                }
              >
                <PatternFields
                  pattern={p}
                  kinds={identifierKinds}
                  kindName={(s) => name(s.label, s.id)}
                  fresh={isFresh("identifier_patterns", p.id)}
                  taken={patterns.filter((_, i) => i !== index).map((x) => x.id)}
                  errorAt={(field) => errorAt("identifier_patterns", index, field)}
                  onChange={(change) =>
                    update((d) => {
                      const item = (d.identifier_patterns ?? [])[index];
                      const before = item.id;
                      change(item);
                      if (isFresh("identifier_patterns", before) && item.id === before) {
                        const taken = (d.identifier_patterns ?? [])
                          .filter((_, i) => i !== index)
                          .map((x) => x.id);
                        item.id = makeId(item.label.en ?? "", taken);
                      }
                      if (item.id !== before) markFresh("identifier_patterns", item.id, before);
                    })
                  }
                />
              </ItemRow>
            );
          })}
        </div>
        {identifierKinds.length > 0 && (
          <button
            className={`${button} mt-2`}
            onClick={() =>
              update((d) => {
                const list = (d.identifier_patterns ??= []);
                const item = newPattern(
                  list.map((x) => x.id),
                  identifierKinds[0].id,
                );
                list.push(item);
                markFresh("identifier_patterns", item.id);
                setOpenItem(`identifier_patterns:${list.length - 1}`);
              })
            }
          >
            <Plus className="h-3.5 w-3.5" />
            {tm("Add a pattern")}
          </button>
        )}
      </Fold>

      <Fold title={tm("Interface and questions")} count={starters.length} defaultOpen>
        <FieldLabel text={tm("Name of the relationship view (empty: Connections)")} />
        <LangFields
          value={ui.graph_label ?? {}}
          optional
          error={errorAt(undefined, undefined, "ui.graph_label")}
          onChange={(v) => update((d) => ((d.ui ??= {}).graph_label = v))}
        />
        <div className="mb-1 mt-3 text-[11px] font-medium text-ink/70">
          {tm("Typical questions of a fresh chat")}
        </div>
        <p className="mb-2 text-[11px] text-ink/50">
          {tm(
            "A question is offered only where every relation type it needs has data the user may see. Its text goes into the input box; the user adds the name.",
          )}
        </p>
        <div className="space-y-1">
          {starters.map((s, index) => {
            const key = `ui.starters:${index}`;
            return (
              <ItemRow
                key={key}
                open={openItem === key}
                onToggle={() => setOpenItem(openItem === key ? null : key)}
                error={Boolean(errorAt("ui.starters", index, ""))}
                title={<>{name(s.label, "") || tm("(no name yet)")}</>}
                missing={[...new Set([...missingLangs(s.label), ...missingLangs(s.template)])]}
                onDelete={() =>
                  update((d) => {
                    d.ui?.starters?.splice(index, 1);
                  })
                }
                extra={
                  <>
                    <button
                      className={iconButton}
                      disabled={index === 0}
                      title={tm("Move up")}
                      aria-label={tm("Move up")}
                      onClick={(e) => {
                        e.stopPropagation();
                        update((d) => moveStarter(d, index, -1));
                      }}
                    >
                      <ArrowUp className="h-3.5 w-3.5" />
                    </button>
                    <button
                      className={iconButton}
                      disabled={index === starters.length - 1}
                      title={tm("Move down")}
                      aria-label={tm("Move down")}
                      onClick={(e) => {
                        e.stopPropagation();
                        update((d) => moveStarter(d, index, 1));
                      }}
                    >
                      <ArrowDown className="h-3.5 w-3.5" />
                    </button>
                  </>
                }
              >
                <FieldLabel text={tm("Button text")} />
                <LangFields
                  value={s.label}
                  error={errorAt("ui.starters", index, "label")}
                  onChange={(v) =>
                    update((d) => {
                      const item = (d.ui?.starters ?? [])[index];
                      item.label = v;
                      if (isFresh("ui.starters", item.id)) {
                        const taken = (d.ui?.starters ?? [])
                          .filter((_, i) => i !== index)
                          .map((x) => x.id);
                        const id = makeId(v.en ?? "", taken);
                        markFresh("ui.starters", id, item.id);
                        item.id = id;
                      }
                    })
                  }
                />
                <FieldLabel text={tm("Question put into the input box")} />
                <LangFields
                  value={s.template}
                  error={errorAt("ui.starters", index, "template")}
                  onChange={(v) =>
                    update((d) => {
                      (d.ui?.starters ?? [])[index].template = v;
                    })
                  }
                />
                <div className="mt-2">
                  <FieldLabel text={tm("Needs data of these relation types")} />
                  <Chips
                    options={customRelations.map(({ r }) => ({
                      value: r.id,
                      label: name(r.label, r.id),
                    }))}
                    value={s.needs}
                    onChange={(v) =>
                      update((d) => {
                        (d.ui?.starters ?? [])[index].needs = v;
                      })
                    }
                  />
                  <FieldError text={errorAt("ui.starters", index, "needs")} />
                </div>
                <div className="mt-2">
                  <FieldLabel text={tm("Suggest a starting entity of this kind")} />
                  <select
                    value={s.subject ?? ""}
                    onChange={(e) =>
                      update((d) => {
                        const item = (d.ui?.starters ?? [])[index];
                        if (e.target.value) item.subject = e.target.value;
                        else delete item.subject;
                      })
                    }
                    className={input}
                  >
                    <option value="">{tm("None")}</option>
                    {ENTITY_TYPES.map((t) => (
                      <option key={t} value={t}>
                        {tm(TYPE_NAME[t])}
                      </option>
                    ))}
                    {subtypes.map((k) => (
                      <option key={k.id} value={k.id}>
                        {name(k.label, k.id)}
                      </option>
                    ))}
                  </select>
                  <FieldError text={errorAt("ui.starters", index, "subject")} />
                </div>
              </ItemRow>
            );
          })}
        </div>
        <button
          className={`${button} mt-2`}
          onClick={() =>
            update((d) => {
              const list = ((d.ui ??= {}).starters ??= []);
              const item = newStarter(list.map((x) => x.id));
              list.push(item);
              markFresh("ui.starters", item.id);
              setOpenItem(`ui.starters:${list.length - 1}`);
            })
          }
        >
          <Plus className="h-3.5 w-3.5" />
          {tm("Add a question")}
        </button>
        <div className="mt-2">
          <Toggle
            checked={ui.rank_starters === true}
            label={tm(
              "Order the questions by the data behind them in the user's scope (otherwise in this order)",
            )}
            onChange={(v) => update((d) => ((d.ui ??= {}).rank_starters = v))}
          />
        </div>
        <div className="mt-3 grid gap-3 md:grid-cols-2">
          <div>
            <FieldLabel text={tm("Example of a shared place in suggestions (e.g. cell)")} />
            <LangFields
              value={ui.copresence_hint ?? {}}
              optional
              compact
              error={errorAt(undefined, undefined, "ui.copresence_hint")}
              onChange={(v) => update((d) => ((d.ui ??= {}).copresence_hint = v))}
            />
            <div className="mt-2">
              <FieldLabel
                text={tm("Offer “who was in the same place at the same time” for these kinds")}
              />
              <Chips
                options={[
                  ...ENTITY_TYPES.map((t) => ({ value: t, label: tm(TYPE_NAME[t]) })),
                  ...subtypes.map((k) => ({ value: k.id, label: name(k.label, k.id) })),
                ]}
                value={ui.copresence_subtypes ?? []}
                onChange={(v) => update((d) => ((d.ui ??= {}).copresence_subtypes = v))}
              />
              <FieldError text={errorAt(undefined, undefined, "ui.copresence_subtypes")} />
            </div>
          </div>
          <div>
            <FieldLabel text={tm("Kind of protected data in notes (e.g. informant)")} />
            <LangFields
              value={ui.protected_hint ?? {}}
              optional
              compact
              error={errorAt(undefined, undefined, "ui.protected_hint")}
              onChange={(v) => update((d) => ((d.ui ??= {}).protected_hint = v))}
            />
          </div>
        </div>
      </Fold>

      <Fold title={tm("Advanced")} open={advanced} onToggle={() => setAdvanced((v) => !v)}>
        <Advanced
          draft={draft}
          errorAt={(field) => errorAt(undefined, undefined, field)}
          onChange={(next) => update((d) => Object.assign(d, next))}
          onReplace={(next) => {
            setDraft(next);
            setFresh({});
            setReview(null);
            setRefusal(null);
          }}
        />
      </Fold>

      <div
        // Down into the tab's bottom padding, so nothing scrolls by under it.
        className="sticky -bottom-4 z-10 flex flex-wrap items-center gap-2 border-t border-ink/10 pb-6 pt-2"
        style={{ backgroundColor: "var(--surface-2)" }}
      >
        <button
          className="inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs disabled:opacity-40"
          style={{ backgroundColor: ACCENT, color: ON_ACCENT }}
          disabled={!dirty || busy !== null}
          onClick={() => void check()}
        >
          {busy === "check" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
          {tm("Review and save…")}
        </button>
        <button
          className={button}
          disabled={!dirty || busy !== null}
          onClick={() => {
            setDraft(clone(profile));
            setFresh({});
            setRefusal(null);
            setReview(null);
          }}
        >
          {tm("Discard changes")}
        </button>
        <span className="text-[11px] text-ink/50">
          {dirty ? tm("Unsaved changes") : tm("No changes")}
        </span>
      </div>

      {review && (
        <Modal onClose={() => setReview(null)} title={tm("Save as a new version?")}>
          {review.changes.length ? (
            <ul className="max-h-64 list-disc space-y-0.5 overflow-y-auto pl-5 text-[12px] text-ink/80">
              {review.changes.map((c, i) => (
                <li key={i}>{fill(tm(c.text), c.values)}</li>
              ))}
            </ul>
          ) : (
            <p className="text-[12px] text-ink/70">{tm("Nothing changed.")}</p>
          )}
          <div
            className={`mt-3 rounded-lg border px-3 py-2 text-[12px] ${
              review.reprocess
                ? "border-amber-400/50 bg-amber-400/10 text-amber-800 dark:text-amber-100"
                : "border-ink/10 text-ink/70"
            }`}
          >
            {tm(
              review.reprocess
                ? "The extraction rules change: the documents must be read again (Processing tab). Until then the graph shows what the old rules found."
                : "The extraction rules stay the same: no document has to be read again.",
            )}
          </div>
          <div className="mt-3 flex justify-end gap-2">
            <button className={button} onClick={() => setReview(null)}>
              {tm("Back")}
            </button>
            <button
              className="inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs disabled:opacity-40"
              style={{ backgroundColor: ACCENT, color: ON_ACCENT }}
              disabled={busy !== null || !review.changes.length}
              onClick={() => void save()}
            >
              {busy === "save" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              {fill(tm("Save as version {v}"), { v: profile.version + 1 })}
            </button>
          </div>
        </Modal>
      )}

      {switching && (
        <Modal
          onClose={() => setSwitching(null)}
          title={fill(tm("Switch to the template “{name}”?"), {
            name: name(switching.template.name, switching.template.id),
          })}
        >
          <div className="space-y-2 text-[12px] text-ink/80">
            <p>
              {tm(
                "The whole profile is replaced by the template. Nothing is saved yet: you can still change it and then save it as a new version.",
              )}
            </p>
            <Lost title={tm("Entity kinds that disappear")} items={switching.removed.kinds} />
            <Lost title={tm("Relation types that disappear")} items={switching.removed.relations} />
            <Lost
              title={tm("Structured sources that disappear")}
              items={switching.removed.sources}
            />
            {switching.template.id !== profile.id && (
              <div className="rounded-lg border border-amber-400/50 bg-amber-400/10 px-3 py-2 text-amber-800 dark:text-amber-100">
                {tm(
                  "After saving, every document must be read again with the new profile (Processing tab). Until then the graph shows what the old profile found.",
                )}
              </div>
            )}
          </div>
          <div className="mt-3 flex justify-end gap-2">
            <button className={button} onClick={() => setSwitching(null)}>
              {tm("Cancel")}
            </button>
            <button
              className="rounded-full px-3 py-1 text-xs"
              style={{ backgroundColor: ACCENT, color: ON_ACCENT }}
              onClick={applySwitch}
            >
              {tm("Use the template")}
            </button>
          </div>
        </Modal>
      )}
    </div>
  );
}

function moveStarter(d: GraphProfile, index: number, by: number) {
  const list = d.ui?.starters;
  if (!list) return;
  const [item] = list.splice(index, 1);
  list.splice(index + by, 0, item);
}

/** Whether the editor shows a field the box refused (else the message stands on top). */
function visibleField(path: FieldPath, advanced: boolean): boolean {
  if (path.list) {
    return ["entity_subtypes", "relation_types", "identifier_patterns", "ui.starters"].includes(
      path.list,
    );
  }
  if (
    [
      "name",
      "ui.graph_label",
      "ui.copresence_hint",
      "ui.protected_hint",
      "ui.copresence_subtypes",
      "ui.rank_starters",
    ].includes(path.field)
  )
    return true;
  return (
    advanced &&
    (["cooccurrence", "resolution", "structured_sources"].includes(path.field.split(".")[0]) ||
      path.field.startsWith("ui.planner_examples"))
  );
}

/* ------------------------------------------------------------- pieces */

function Fold({
  title,
  count,
  defaultOpen = false,
  open: controlled,
  onToggle,
  children,
}: {
  title: string;
  count?: number;
  defaultOpen?: boolean;
  open?: boolean;
  onToggle?: () => void;
  children: ReactNode;
}) {
  const [own, setOwn] = useState(defaultOpen);
  const open = controlled ?? own;
  return (
    <section className="rounded-xl border border-ink/10" style={{ backgroundColor: PANEL }}>
      <button
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-xs font-semibold"
        onClick={() => (onToggle ? onToggle() : setOwn((v) => !v))}
        aria-expanded={open}
      >
        {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
        {title}
        {count !== undefined && <span className="font-normal text-ink/40">{count}</span>}
      </button>
      {open && <div className="border-t border-ink/5 px-3 py-2">{children}</div>}
    </section>
  );
}

function ItemRow({
  title,
  open,
  onToggle,
  onDelete,
  deleteBlocked = null,
  missing,
  error,
  extra,
  children,
}: {
  title: ReactNode;
  open: boolean;
  onToggle: () => void;
  onDelete: () => void;
  deleteBlocked?: string | null;
  missing: LangCode[];
  error: boolean;
  extra?: ReactNode;
  children: ReactNode;
}) {
  const { tm } = useLang();
  return (
    <div
      className={`rounded-lg border ${error ? "border-rose-400/70" : "border-ink/10"}`}
      style={{ backgroundColor: "var(--surface-2)" }}
    >
      <div className="flex items-center gap-1 px-2 py-1">
        <button
          className="flex min-w-0 flex-1 items-center gap-1 text-left text-xs"
          onClick={onToggle}
        >
          {open ? (
            <ChevronDown className="h-3.5 w-3.5 shrink-0" />
          ) : (
            <ChevronRight className="h-3.5 w-3.5 shrink-0" />
          )}
          <span className="truncate">{title}</span>
        </button>
        {error && (
          <TriangleAlert className="h-3.5 w-3.5 text-rose-500" aria-label={tm("Refused")} />
        )}
        {missing.length > 0 && (
          <span
            className="rounded-full bg-amber-400/15 px-1.5 text-[10px] text-amber-800 dark:text-amber-200"
            title={fill(tm("Missing translation: {langs}"), {
              langs: missing.map((l) => LANG_NAME[l]).join(", "),
            })}
          >
            {missing.map((l) => LANG_NAME[l]).join(" ")}
          </span>
        )}
        {extra}
        <button
          className={iconButton}
          onClick={onDelete}
          disabled={Boolean(deleteBlocked)}
          title={deleteBlocked ?? tm("Remove")}
          aria-label={tm("Remove")}
        >
          <Trash2 className="h-3.5 w-3.5" />
        </button>
      </div>
      {open && <div className="border-t border-ink/5 px-3 py-2">{children}</div>}
    </div>
  );
}

function FieldLabel({ text }: { text: string }) {
  return <div className="mb-0.5 mt-1 text-[10px] text-ink/50">{text}</div>;
}

function FieldError({ text }: { text: string | null }) {
  if (!text) return null;
  return <div className="mt-0.5 text-[11px] text-rose-600 dark:text-rose-300">{text}</div>;
}

function Kept({ text }: { text: string }) {
  return <div className="mt-2 text-[10px] text-ink/45">{text}</div>;
}

function Alert({
  text,
  detail,
  detailLabel,
}: {
  text: string;
  detail?: string;
  detailLabel?: string;
}) {
  return (
    <div className="rounded-lg border border-rose-400/40 bg-rose-400/10 px-3 py-2 text-xs text-rose-800 dark:text-rose-100">
      {text}
      {detail && (
        <details className="mt-1 text-[10px] opacity-70">
          <summary className="cursor-pointer">{detailLabel}</summary>
          <span className="font-mono">{detail}</span>
        </details>
      )}
    </div>
  );
}

function Lost({ title, items }: { title: string; items: string[] }) {
  if (!items.length) return null;
  return (
    <div>
      <div className="font-medium">{title}</div>
      <div className="text-ink/60">{items.join(", ")}</div>
    </div>
  );
}

/** One text in the four languages: English required, the others marked when missing. */
function LangFields({
  value,
  onChange,
  error,
  optional = false,
  compact = false,
}: {
  value: GraphLabel;
  onChange: (value: GraphLabel) => void;
  error?: string | null;
  optional?: boolean;
  compact?: boolean;
}) {
  const { tm } = useLang();
  const empty = LANGS.every((l) => !(value[l] ?? "").trim());
  const missing = optional && empty ? [] : missingLangs(value);
  return (
    <div>
      <div className={`grid gap-1 ${compact ? "grid-cols-2" : "grid-cols-2 md:grid-cols-4"}`}>
        {LANGS.map((l) => {
          const lacking = missing.includes(l);
          return (
            <label key={l} className="block">
              <span className="mb-0.5 block text-[10px] text-ink/45">{LANG_NAME[l]}</span>
              <input
                value={value[l] ?? ""}
                onChange={(e) => onChange({ ...value, [l]: e.target.value })}
                className={`${input} ${
                  lacking ? (l === "en" ? "border-rose-400/70" : "border-amber-400/70") : ""
                }`}
              />
            </label>
          );
        })}
      </div>
      {error ? null : missing.includes("en") ? (
        <FieldError text={tm("English is required.")} />
      ) : (
        missing.length > 0 && (
          <div className="mt-0.5 text-[10px] text-amber-700 dark:text-amber-200">
            {fill(tm("Missing translation: {langs}"), {
              langs: missing.map((l) => LANG_NAME[l]).join(", "),
            })}
          </div>
        )
      )}
      <FieldError text={error ?? null} />
    </div>
  );
}

function IdField({
  value,
  editable,
  taken,
  upper = false,
  error,
  onChange,
}: {
  value: string;
  editable: boolean;
  taken: string[];
  upper?: boolean;
  error: string | null;
  onChange: (id: string) => void;
}) {
  const { tm } = useLang();
  const clash = taken.some((t) => t.toLowerCase() === value.toLowerCase());
  const bad = !idValid(value, upper);
  return (
    <div>
      <FieldLabel text={tm("Id")} />
      <input
        value={value}
        disabled={!editable}
        onChange={(e) =>
          onChange(upper ? e.target.value.toUpperCase() : e.target.value.toLowerCase())
        }
        className={`${input} font-mono disabled:opacity-60`}
        title={editable ? undefined : tm("A saved id is kept: the graph data refers to it.")}
      />
      {clash && <FieldError text={tm("This id is already taken.")} />}
      {!clash && bad && (
        <FieldError
          text={tm(
            upper
              ? "Capital letters, digits and _ only, starting with a letter."
              : "Small letters, digits and _ only, starting with a letter.",
          )}
        />
      )}
      <FieldError text={error} />
    </div>
  );
}

/** A many-of choice as toggle chips. */
function Chips({
  options,
  value,
  onChange,
}: {
  options: { value: string; label: string }[];
  value: string[];
  onChange: (value: string[]) => void;
}) {
  const { tm } = useLang();
  if (!options.length)
    return <div className="text-[11px] text-ink/40">{tm("Nothing to choose from.")}</div>;
  return (
    <div className="flex flex-wrap gap-1">
      {options.map((o) => {
        const on = value.includes(o.value);
        return (
          <button
            key={o.value}
            type="button"
            aria-pressed={on}
            onClick={() => onChange(on ? value.filter((v) => v !== o.value) : [...value, o.value])}
            className={`rounded-full border px-2 py-0.5 text-[11px] transition ${
              on ? "border-transparent" : "border-ink/15 text-ink/70 hover:bg-ink/10"
            }`}
            style={on ? { backgroundColor: ACCENT, color: ON_ACCENT } : undefined}
          >
            {o.label}
          </button>
        );
      })}
    </div>
  );
}

/** Words as chips: Enter or a comma adds one, × removes it. */
function TagInput({
  value,
  onChange,
  placeholder,
}: {
  value: string[];
  onChange: (value: string[]) => void;
  placeholder: string;
}) {
  const { tm } = useLang();
  const [text, setText] = useState("");
  function add() {
    const words = text
      .split(",")
      .map((w) => w.trim())
      .filter((w) => w && !value.includes(w));
    if (words.length) onChange([...value, ...words]);
    setText("");
  }
  return (
    <div className="flex flex-wrap items-center gap-1 rounded-md border border-ink/15 bg-ink/5 px-1.5 py-1">
      {value.map((w) => (
        <span
          key={w}
          className="inline-flex items-center gap-0.5 rounded-full bg-ink/10 px-2 text-[11px]"
        >
          {w}
          <button
            aria-label={tm("Remove")}
            className="text-ink/50 hover:text-ink"
            onClick={() => onChange(value.filter((x) => x !== w))}
          >
            <X className="h-3 w-3" />
          </button>
        </span>
      ))}
      <input
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === ",") {
            e.preventDefault();
            add();
          } else if (e.key === "Backspace" && !text && value.length) {
            onChange(value.slice(0, -1));
          }
        }}
        onBlur={add}
        placeholder={value.length ? "" : placeholder}
        className="min-w-24 flex-1 bg-transparent px-1 text-[11px] text-ink outline-none"
      />
    </div>
  );
}

function Toggle({
  checked,
  label,
  onChange,
}: {
  checked: boolean;
  label: string;
  onChange: (value: boolean) => void;
}) {
  return (
    <label className="flex cursor-pointer items-center gap-1.5 text-[11px] text-ink/75">
      <input
        type="checkbox"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        className="h-3.5 w-3.5 accent-[#8C49E9]"
      />
      {label}
    </label>
  );
}

function PatternFields({
  pattern,
  kinds,
  kindName,
  fresh,
  taken,
  errorAt,
  onChange,
}: {
  pattern: GraphIdentifierPattern;
  kinds: GraphSubtype[];
  kindName: (s: GraphSubtype) => string;
  fresh: boolean;
  taken: string[];
  errorAt: (field: string) => string | null;
  onChange: (change: (p: GraphIdentifierPattern) => void) => void;
}) {
  const { tm } = useLang();
  const [example, setExample] = useState("");
  const result = example.trim() ? testPattern(pattern.regex, example, pattern.normalize) : null;
  return (
    <div>
      <FieldLabel text={tm("Name")} />
      <LangFields
        value={pattern.label}
        error={errorAt("label")}
        onChange={(v) => onChange((p) => (p.label = v))}
      />
      <div className="mt-2 grid gap-2 md:grid-cols-3">
        <div>
          <FieldLabel text={tm("Identifier kind")} />
          <select
            value={pattern.subtype}
            onChange={(e) => onChange((p) => (p.subtype = e.target.value))}
            className={input}
          >
            {kinds.map((s) => (
              <option key={s.id} value={s.id}>
                {kindName(s)}
              </option>
            ))}
          </select>
          <FieldError text={errorAt("subtype")} />
        </div>
        <div>
          <FieldLabel text={tm("Written form stored")} />
          <select
            value={pattern.normalize}
            onChange={(e) => onChange((p) => (p.normalize = e.target.value))}
            className={input}
          >
            {NORMALIZERS.map((n) => (
              <option key={n} value={n}>
                {tm(NORMALIZE_TEXT[n])}
              </option>
            ))}
          </select>
          <FieldError text={errorAt("normalize")} />
        </div>
        <IdField
          value={pattern.id}
          editable={fresh}
          taken={taken}
          error={errorAt("id")}
          onChange={(id) => onChange((p) => (p.id = id))}
        />
      </div>
      <FieldLabel text={tm("Pattern (regular expression)")} />
      <input
        value={pattern.regex}
        onChange={(e) => onChange((p) => (p.regex = e.target.value))}
        className={`${input} font-mono`}
        spellCheck={false}
      />
      <FieldError text={errorAt("regex")} />
      <FieldLabel text={tm("Try it: type an example text")} />
      <input
        value={example}
        onChange={(e) => setExample(e.target.value)}
        className={input}
        placeholder={tm("e.g. a sentence from a document")}
      />
      {result && (
        <div className="mt-1 text-[11px]">
          {!result.ok ? (
            <span className="text-amber-700 dark:text-amber-200">
              {tm("The browser cannot read this pattern; the box checks it when you save.")}
            </span>
          ) : result.found.length ? (
            <ul className="space-y-0.5">
              {result.found.map((f, i) => (
                <li key={i} className="text-emerald-700 dark:text-emerald-300">
                  ✓ <span className="font-mono">{f.text}</span>
                  {f.value !== f.text && (
                    <span className="text-ink/50">
                      {" "}
                      → <span className="font-mono">{f.value}</span>
                    </span>
                  )}
                </li>
              ))}
            </ul>
          ) : (
            <span className="text-ink/60">{tm("No match in the example.")}</span>
          )}
        </div>
      )}
    </div>
  );
}

/** The rarely changed parts, and the whole profile as JSON. */
function Advanced({
  draft,
  errorAt,
  onChange,
  onReplace,
}: {
  draft: GraphProfile;
  errorAt: (field: string) => string | null;
  onChange: (next: Partial<GraphProfile>) => void;
  onReplace: (next: GraphProfile) => void;
}) {
  const { tm } = useLang();
  const co = (draft.cooccurrence as { window?: string; max_entities?: number } | undefined) ?? {};
  return (
    <div className="space-y-3">
      <div>
        <div className="text-[11px] font-medium text-ink/70">{tm("Mentioned together")}</div>
        <p className="text-[10px] text-ink/45">
          {tm(
            "Entities named close to each other get a weak link; very crowded passages (lists) are skipped.",
          )}
        </p>
        <div className="mt-1 grid gap-2 md:grid-cols-2">
          <div>
            <FieldLabel text={tm("How close")} />
            <select
              value={co.window ?? "sentence"}
              onChange={(e) => onChange({ cooccurrence: { ...co, window: e.target.value } })}
              className={input}
            >
              {CO_WINDOWS.map((w) => (
                <option key={w} value={w}>
                  {tm(WINDOW_TEXT[w])}
                </option>
              ))}
            </select>
          </div>
          <div>
            <FieldLabel text={tm("At most this many entities in one passage")} />
            <input
              type="number"
              min={2}
              max={500}
              value={co.max_entities ?? 25}
              onChange={(e) =>
                onChange({ cooccurrence: { ...co, max_entities: Number(e.target.value) } })
              }
              className={input}
            />
          </div>
        </div>
        <FieldError text={errorAt("cooccurrence")} />
      </div>
      <PlannerExamples
        value={draft.ui?.planner_examples ?? {}}
        errorAt={errorAt}
        onChange={(examples) =>
          onChange({ ui: { ...(draft.ui ?? {}), planner_examples: examples } })
        }
      />
      <JsonPart
        title={tm("Rules for merging the same entity")}
        value={draft.resolution ?? {}}
        error={errorAt("resolution")}
        onApply={(v) => onChange({ resolution: v })}
      />
      <JsonPart
        title={tm("Structured sources")}
        hint={tm("Learning a new source from a sample file is on the Processing tab.")}
        value={draft.structured_sources ?? []}
        error={errorAt("structured_sources")}
        onApply={(v) => onChange({ structured_sources: v })}
      />
      <JsonPart
        title={tm("The whole profile (JSON)")}
        value={draft}
        rows={16}
        onApply={(v) => {
          if (v && typeof v === "object" && !Array.isArray(v)) onReplace(v as GraphProfile);
        }}
      />
    </div>
  );
}

const EXAMPLE_TEXT: Record<(typeof PLANNER_EXAMPLE_KEYS)[number], string> = {
  find_pattern: "A chain of links",
  person_chain: "A chain through a person's contacts",
  count_entity: "A ranking of the most linked",
  count_other: "What is linked to one entity most often",
  count_period: "A count over time",
  sequence: "One event after another",
  relation_words: "Words for kinds of links",
  identifier_chain: "A chain that starts from an identifier",
  kind_words: "Role or category words (never names)",
  two_part: "A question whose second part needs the first answer",
  investigate_chain: "The chain an investigation follows",
  investigate_people: "The further people an investigation reaches",
  investigate_levels: "The levels of an investigation",
};

/** E34 F4: the examples the analyst planner is taught with, one English line
 *  each; an empty one takes the box's neutral example. */
function PlannerExamples({
  value,
  errorAt,
  onChange,
}: {
  value: Record<string, string>;
  errorAt: (field: string) => string | null;
  onChange: (value: Record<string, string>) => void;
}) {
  const { tm } = useLang();
  return (
    <div>
      <div className="text-[11px] font-medium text-ink/70">
        {tm("Examples of the question planner")}
      </div>
      <p className="text-[10px] text-ink/45">
        {tm(
          "English examples the model gets when it plans how to answer a question about the graph, in this industry's words. Empty: a neutral example. A change alters how questions are planned: try the typical questions after saving.",
        )}
      </p>
      <div className="mt-1 space-y-1.5">
        {PLANNER_EXAMPLE_KEYS.map((key) => (
          <div key={key}>
            <FieldLabel text={tm(EXAMPLE_TEXT[key])} />
            <textarea
              value={value[key] ?? ""}
              rows={2}
              spellCheck={false}
              onChange={(e) => onChange({ ...value, [key]: e.target.value.replace(/\n/g, " ") })}
              className={input}
            />
            <FieldError text={errorAt(`ui.planner_examples.${key}`)} />
          </div>
        ))}
      </div>
    </div>
  );
}

function JsonPart({
  title,
  hint,
  value,
  error,
  rows = 6,
  onApply,
}: {
  title: string;
  hint?: string;
  value: unknown;
  error?: string | null;
  rows?: number;
  onApply: (value: unknown) => void;
}) {
  const { tm } = useLang();
  const [text, setText] = useState<string | null>(null);
  const [bad, setBad] = useState(false);
  return (
    <div>
      <div className="text-[11px] font-medium text-ink/70">{title}</div>
      {hint && <p className="text-[10px] text-ink/45">{hint}</p>}
      {text === null ? (
        <button
          className={`${button} mt-1`}
          onClick={() => setText(JSON.stringify(value, null, 2))}
        >
          {tm("Edit as JSON")}
        </button>
      ) : (
        <>
          <textarea
            value={text}
            onChange={(e) => {
              setText(e.target.value);
              setBad(false);
            }}
            rows={rows}
            spellCheck={false}
            className={`${input} mt-1 font-mono`}
          />
          {bad && <FieldError text={tm("Invalid JSON.")} />}
          <div className="mt-1 flex gap-2">
            <button
              className={button}
              onClick={() => {
                try {
                  onApply(JSON.parse(text));
                  setText(null);
                } catch {
                  setBad(true);
                }
              }}
            >
              {tm("Use this")}
            </button>
            <button className={button} onClick={() => setText(null)}>
              {tm("Cancel")}
            </button>
          </div>
        </>
      )}
      <FieldError text={error ?? null} />
    </div>
  );
}

function Modal({
  title,
  onClose,
  children,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
}) {
  return (
    <div
      className="fixed inset-0 z-[90] grid place-items-center bg-black/60 p-4 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-label={title}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
      onKeyDown={(e) => {
        if (e.key === "Escape") onClose();
      }}
    >
      <div
        className="w-full max-w-lg rounded-2xl border border-ink/10 p-4 text-ink shadow-2xl shadow-shade/60"
        style={{ backgroundColor: "var(--surface-1)" }}
      >
        <div className="mb-2 text-[13px] font-semibold">{title}</div>
        {children}
      </div>
    </div>
  );
}
