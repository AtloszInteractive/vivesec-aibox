/* E32 S8b: the sample role of an office task: choosing the sample (a file of
   the pack or a library template), confirming the box's suggestion, and the
   result of filling it. The box decides every rule; this only shows it. */

import { useEffect, useState } from "react";
import {
  AlertTriangle,
  Check,
  FileSpreadsheet,
  FileText,
  Info,
  LayoutTemplate,
  Library,
  Loader2,
  Presentation,
  X,
} from "lucide-react";
import { useLang } from "./i18n";
import { ACCENT_TEXT } from "./brand";
import {
  formatLabel,
  libraryFormat,
  noticeLines,
  pathName,
  type SampleChoice,
} from "./office-template";
import {
  listTemplateLibrary,
  type LibraryTemplate,
  type OfficeTaskView,
  type SuggestedSample,
} from "@/lib/api/rag.functions";

const BUTTON =
  "inline-flex items-center gap-1.5 rounded-lg border border-ink/15 px-2.5 py-1 text-xs transition hover:bg-ink/10 disabled:cursor-default disabled:opacity-50";
const NOTE_AMBER =
  "rounded-lg border border-amber-300/40 bg-amber-400/10 px-3 py-2 text-[12px] text-amber-800 dark:text-amber-50";

function FormatIcon({ format, className }: { format: string; className?: string }) {
  if (format === "xlsx") {
    return <FileSpreadsheet className={`${className} text-emerald-700 dark:text-emerald-300`} />;
  }
  if (format === "pptx") {
    return <Presentation className={`${className} text-orange-700 dark:text-orange-300`} />;
  }
  return <FileText className={className} style={{ color: ACCENT_TEXT }} />;
}

/** The library templates the caller may choose (the box decides which). A box
 *  without a library, or one that cannot list it, simply offers none. */
function useLibrary(drive: string, drives?: string[]) {
  const [templates, setTemplates] = useState<LibraryTemplate[] | null>(null);
  const key = (drives ?? []).join("|");
  useEffect(() => {
    let cancelled = false;
    listTemplateLibrary(drive || undefined, drives)
      .then((res) => {
        if (!cancelled) setTemplates(res.configured ? res.templates : []);
      })
      .catch(() => {
        if (!cancelled) setTemplates([]);
      });
    return () => {
      cancelled = true;
    };
    // `drives` is compared by content: the effect must not run on every render
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [drive, key]);
  return templates;
}

/** The one-click "use this file as the sample" of a chosen file. */
export function SampleToggle({
  active,
  onClick,
  disabled,
}: {
  active: boolean;
  onClick: () => void;
  disabled?: boolean;
}) {
  const { tm } = useLang();
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-pressed={active}
      className={`rounded p-0.5 transition disabled:opacity-50 ${active ? "" : "text-ink/45 hover:text-ink"}`}
      style={active ? { color: ACCENT_TEXT } : undefined}
      title={active ? tm("Not the sample: use it as data") : tm("Use as the sample")}
      aria-label={active ? tm("Not the sample: use it as data") : tm("Use as the sample")}
    >
      <LayoutTemplate className="h-3 w-3" />
    </button>
  );
}

/** What the box suggests as the sample, to be confirmed: never used unasked. */
export function SampleSuggestion({
  suggestion,
  onUse,
  onDismiss,
  busy = false,
}: {
  suggestion: SuggestedSample;
  onUse: () => void;
  onDismiss?: () => void;
  busy?: boolean;
}) {
  const { tm } = useLang();
  const name = pathName(suggestion.path);
  const text =
    suggestion.by === "folder"
      ? tm("{name} looks like a sample by its folder. Use it as the sample?")
      : suggestion.by === "extension"
        ? tm("{name} is a template file. Use it as the sample?")
        : tm("{name} looks like a sample by its name. Use it as the sample?");
  return (
    <div className={`${NOTE_AMBER} flex flex-wrap items-center gap-2`}>
      <LayoutTemplate className="h-3.5 w-3.5 shrink-0" />
      <span className="min-w-0 flex-1" title={suggestion.path}>
        {text.replace("{name}", name)}
      </span>
      <button type="button" onClick={onUse} disabled={busy} className={BUTTON}>
        {busy ? (
          <Loader2 className="h-3.5 w-3.5 animate-spin" />
        ) : (
          <Check className="h-3.5 w-3.5" />
        )}
        {tm("Use as the sample")}
      </button>
      {onDismiss && (
        <button type="button" onClick={onDismiss} disabled={busy} className={BUTTON}>
          {tm("No, it is data")}
        </button>
      )}
    </div>
  );
}

function SampleChip({
  choice,
  onClear,
  disabled,
}: {
  choice: SampleChoice;
  onClear: () => void;
  disabled?: boolean;
}) {
  const { tm } = useLang();
  const name = choice.kind === "path" ? pathName(choice.path) : choice.name;
  return (
    <span
      className="inline-flex max-w-full items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px]"
      style={{ borderColor: ACCENT_TEXT }}
      title={choice.kind === "path" ? choice.path : name}
    >
      {choice.kind === "library" ? (
        <Library className="h-3 w-3 shrink-0" style={{ color: ACCENT_TEXT }} />
      ) : (
        <LayoutTemplate className="h-3 w-3 shrink-0" style={{ color: ACCENT_TEXT }} />
      )}
      <span className="min-w-0 truncate">{tm("Sample: {name}").replace("{name}", name)}</span>
      <button
        type="button"
        onClick={onClear}
        disabled={disabled}
        className="text-ink/45 hover:text-ink disabled:opacity-50"
        title={tm("Remove the sample")}
        aria-label={tm("Remove the sample")}
      >
        <X className="h-3 w-3" />
      </button>
    </span>
  );
}

/** The template library as a list to choose the sample from. */
function LibraryPicker({
  templates,
  onPick,
  disabled,
}: {
  templates: LibraryTemplate[];
  onPick: (entry: LibraryTemplate) => void;
  disabled?: boolean;
}) {
  const { tm } = useLang();
  const [open, setOpen] = useState(false);
  return (
    <div className="space-y-1">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        disabled={disabled}
        className={BUTTON}
        aria-expanded={open}
      >
        <Library className="h-3.5 w-3.5" />
        {tm("Template from the library")}
        <span className="text-ink/50">· {templates.length}</span>
      </button>
      {open && (
        <ul className="max-h-44 space-y-0.5 overflow-y-auto rounded-lg border border-ink/10 bg-shade/20 p-1">
          {templates.map((entry) => (
            <li key={entry.id}>
              <button
                type="button"
                onClick={() => {
                  onPick(entry);
                  setOpen(false);
                }}
                className="flex w-full items-center gap-2 rounded px-1.5 py-1 text-left text-xs hover:bg-ink/5"
              >
                <FormatIcon format={entry.format} className="h-3.5 w-3.5 shrink-0" />
                <span className="min-w-0 flex-1 truncate">{entry.name}</span>
                <span className="shrink-0 text-[10.5px] text-ink/50">{libraryFormat(entry)}</span>
                {entry.defaultMaster && (
                  <span className="shrink-0 rounded-full border border-ink/15 px-1.5 text-[10px] text-ink/55">
                    {tm("Default master")}
                  </span>
                )}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** The sample role in the composer and the proposal: the chosen sample, the
 *  library, the box-like suggestion from the chosen files' names and the
 *  switch for the own report. The files themselves are marked in their own
 *  list (SampleToggle). */
export function SampleOptions({
  drive,
  drives,
  sample,
  onSample,
  withReport,
  onWithReport,
  suggestion,
  onDismissSuggestion,
  disabled,
  dataMissing,
  compact = false,
}: {
  drive: string;
  drives?: string[];
  sample: SampleChoice | null;
  onSample: (choice: SampleChoice | null) => void;
  withReport: boolean;
  onWithReport: (value: boolean) => void;
  /** A guess from the chosen files' names (the box decides when it runs). */
  suggestion?: SuggestedSample | null;
  onDismissSuggestion?: () => void;
  disabled?: boolean;
  /** The only chosen file is the sample: there is no data left. */
  dataMissing?: boolean;
  /** No hint about marking a chosen file (there is no file list here). */
  compact?: boolean;
}) {
  const { tm } = useLang();
  const library = useLibrary(drive, drives);
  const hasLibrary = !!library && library.length > 0;
  return (
    <div className="space-y-2">
      {sample ? (
        <div className="space-y-1.5">
          <SampleChip choice={sample} onClear={() => onSample(null)} disabled={disabled} />
          <div className="text-[11px] text-ink/55">
            {tm(
              "The result follows this sample's structure and wording and is saved in its format. The sample itself is never used as data.",
            )}
          </div>
          <label className="flex items-start gap-2 text-[11.5px] text-ink/75">
            <input
              type="checkbox"
              checked={withReport}
              disabled={disabled}
              onChange={(e) => onWithReport(e.target.checked)}
              className="mt-0.5"
            />
            <span>
              {tm("Also make the task's own report")}
              <span className="block text-[11px] text-ink/50">
                {tm(
                  "The own report holds the computation trail and the controls. Off: only the filled sample is made.",
                )}
              </span>
            </span>
          </label>
          {dataMissing && (
            <div className={NOTE_AMBER}>
              {tm("Choose at least one data file besides the sample.")}
            </div>
          )}
        </div>
      ) : (
        <>
          {suggestion && (
            <SampleSuggestion
              suggestion={suggestion}
              onUse={() => onSample({ kind: "path", path: suggestion.path })}
              onDismiss={onDismissSuggestion}
            />
          )}
          <div className="text-[11px] text-ink/55">
            {compact
              ? tm("A sample gives the result's structure and wording.")
              : hasLibrary
                ? tm(
                    "A sample gives the result's structure and wording. Mark one chosen file as the sample (the others stay data), or take a template from the library.",
                  )
                : tm(
                    "A sample gives the result's structure and wording. Mark one chosen file as the sample; the others stay data.",
                  )}
          </div>
        </>
      )}
      {hasLibrary && !sample && (
        <LibraryPicker
          templates={library}
          disabled={disabled}
          onPick={(entry) => onSample({ kind: "library", id: entry.id, name: entry.name })}
        />
      )}
    </div>
  );
}

/** The sample of a finished task in its view: what it followed, and the box's
 *  suggestion when none was named, to be confirmed. */
export function SampleSummary({
  view,
  canConfirm,
  confirming,
  onConfirm,
}: {
  view: OfficeTaskView;
  canConfirm: boolean;
  confirming: boolean;
  onConfirm: (path: string) => void;
}) {
  const { tm } = useLang();
  const named = view.template?.sample?.name;
  const sample = view.sample;
  if (!sample && !view.suggestedSample) return null;
  return (
    <div className="space-y-1.5">
      {sample && (
        <div className="flex flex-wrap items-center gap-1.5 text-[11.5px] text-ink/70">
          <LayoutTemplate className="h-3.5 w-3.5 shrink-0" style={{ color: ACCENT_TEXT }} />
          <span>
            {tm("Sample: {name}").replace(
              "{name}",
              named || ("path" in sample ? pathName(sample.path) : sample.library),
            )}
          </span>
          {view.withReport && <span className="text-ink/50">· {tm("with the own report")}</span>}
        </div>
      )}
      {!sample && view.suggestedSample && canConfirm && (
        <SampleSuggestion
          suggestion={view.suggestedSample}
          busy={confirming}
          onUse={() => onConfirm((view.suggestedSample as SuggestedSample).path)}
        />
      )}
    </div>
  );
}

/** The summary line of what was filled, per format. */
function fillSummary(summary: Record<string, unknown>, format: string, tm: (s: string) => string) {
  const num = (key: string) => (typeof summary[key] === "number" ? (summary[key] as number) : null);
  if (format === "docx" && num("filled") !== null) {
    return tm("{filled} places filled, {unfilled} left open.")
      .replace("{filled}", String(num("filled")))
      .replace("{unfilled}", String(num("unfilled") ?? 0));
  }
  if (format === "xlsx" && num("ranges") !== null) {
    return tm("{ranges} data ranges and {cells} input cells filled; {formulas} formulas kept.")
      .replace("{ranges}", String(num("ranges")))
      .replace("{cells}", String(num("input_cells") ?? 0))
      .replace("{formulas}", String(num("formulas") ?? 0));
  }
  if (format === "pptx" && num("slides") !== null) {
    return tm("{slides} slides on the layouts of the master.").replace(
      "{slides}",
      String(num("slides")),
    );
  }
  return null;
}

const CONTROL_STATUS: Record<string, string> = {
  passed: "Matches the task",
  failed: "Differs from the task",
  not_computed: "Not computed here",
  corrected: "Corrected",
};

/** What was made of the sample: the filled file, or why the own report instead,
 *  the notices in words and the controls in short. */
export function TemplateResultBox({ view }: { view: OfficeTaskView }) {
  const { tm } = useLang();
  const result = view.template;
  if (!result) return null;
  const filled = result.status === "filled";
  const name = result.sample?.name || "";
  const lines = noticeLines(result.notices, tm);
  const summary = filled ? fillSummary(result.summary, result.format, tm) : null;
  const controls = result.controls.slice(0, 8);
  return (
    <div className="space-y-2 rounded-xl border border-ink/10 bg-ink/[0.04] p-3">
      <div className="flex flex-wrap items-center gap-2 text-[12px]">
        {filled ? (
          <FormatIcon format={result.format} className="h-4 w-4 shrink-0" />
        ) : (
          <AlertTriangle className="h-4 w-4 shrink-0 text-amber-700 dark:text-amber-300" />
        )}
        <span className="min-w-0 flex-1 font-medium">
          {filled
            ? tm("Filled sample: {name}").replace("{name}", name)
            : tm("The sample {name} was not filled; the own report was made instead.").replace(
                "{name}",
                name,
              )}
        </span>
        {result.format && (
          <span className="rounded-full border border-ink/15 px-1.5 text-[10.5px] text-ink/60">
            {formatLabel(result.format)}
          </span>
        )}
      </div>
      {result.sample && (
        <div className="text-[11px] text-ink/55">
          {result.sample.source === "library"
            ? tm("From the template library.")
            : tm("From your files.")}
        </div>
      )}
      {summary && <div className="text-[11.5px] text-ink/70">{summary}</div>}
      {lines.length > 0 && (
        <ul className="space-y-1">
          {lines.map((line, index) => (
            <li
              key={`${line.code}-${index}`}
              className={`flex items-start gap-1.5 text-[11.5px] ${
                line.level === "warn" ? "text-amber-800 dark:text-amber-100" : "text-ink/65"
              }`}
            >
              {line.level === "warn" ? (
                <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
              ) : (
                <Info className="mt-0.5 h-3 w-3 shrink-0" />
              )}
              <span>{line.text}</span>
            </li>
          ))}
        </ul>
      )}
      {filled && controls.length > 0 && (
        <div className="space-y-0.5 border-t border-ink/10 pt-2">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-ink/40">
            {tm("Controls")}
          </div>
          {controls.map((control, index) => {
            const status = String(control.status ?? "");
            const label =
              control.control === "old_values"
                ? tm("Values of the earlier period")
                : String(control.label || control.cell || "");
            return (
              <div key={index} className="flex items-center gap-1.5 text-[11.5px] text-ink/70">
                {status === "passed" ? (
                  <Check className="h-3 w-3 shrink-0 text-emerald-600 dark:text-emerald-300" />
                ) : (
                  <AlertTriangle className="h-3 w-3 shrink-0 text-amber-700 dark:text-amber-300" />
                )}
                <span className="min-w-0 flex-1 truncate">{label}</span>
                <span className="shrink-0 text-ink/55">{tm(CONTROL_STATUS[status] ?? status)}</span>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
