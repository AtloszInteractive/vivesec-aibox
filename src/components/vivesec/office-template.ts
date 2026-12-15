/* E32 S8b: the sample of an office task, UI side (no React).

   The box decides what a sample is, whether it may be used and how it is
   filled. This module only words what the box reports (notices, fallback
   reasons, refusals) and makes the same guess from file names as the box does
   (sample_fill.suggest), so a hint can show before a task starts. The box's
   own suggestion, in the reply and in the task view, is the one that counts. */

import type {
  LibraryTemplate,
  OfficeTemplateResult,
  SuggestedSample,
  TaskSample,
  TemplateNotice,
} from "@/lib/api/rag.functions";

type Tm = (text: string) => string;

/** What a request names as the sample, as the composer keeps it. */
export type SampleChoice =
  | { kind: "path"; path: string }
  | { kind: "library"; id: string; name: string };

export function sampleParam(choice: SampleChoice | null): TaskSample | undefined {
  if (!choice) return undefined;
  return choice.kind === "path" ? { path: choice.path } : { library: choice.id };
}

export function sameSample(a: SampleChoice | null, b: SampleChoice | null) {
  if (!a || !b) return a === b;
  if (a.kind === "path" && b.kind === "path") return a.path === b.path;
  return a.kind === "library" && b.kind === "library" && a.id === b.id;
}

const SAMPLE_EXT = ["docx", "dotx", "xlsx", "xltx", "pptx", "potx"];
const TEMPLATE_EXT = ["dotx", "xltx", "potx"];
const SAMPLE_WORDS = ["sablon", "minta", "template", "vorlage", "skabelon"];

function extensionOf(path: string) {
  const name = path.split("/").pop() ?? path;
  const dot = name.lastIndexOf(".");
  return dot > 0 ? name.slice(dot + 1).toLowerCase() : "";
}

function words(text: string) {
  return text
    .normalize("NFKD")
    .replace(/\p{M}+/gu, "")
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter(Boolean);
}

function hasSampleWord(text: string) {
  return words(text).some((word) => SAMPLE_WORDS.some((key) => word.startsWith(key)));
}

/** The file of `paths` that looks like a sample (the box's rule: a Word, Excel
 *  or PowerPoint file whose name or folder says sample/template, or that has a
 *  template extension), or null. */
export function predictSample(paths: string[]): SuggestedSample | null {
  let best: { rank: number; hit: SuggestedSample } | null = null;
  for (const path of paths) {
    const ext = extensionOf(path);
    if (!SAMPLE_EXT.includes(ext)) continue;
    const parts = path.replace(/\/+$/, "").split("/");
    const name = parts[parts.length - 1];
    const stem = name.includes(".") ? name.slice(0, name.lastIndexOf(".")) : name;
    let rank: number;
    let by: SuggestedSample["by"];
    if (TEMPLATE_EXT.includes(ext)) [rank, by] = [0, "extension"];
    else if (hasSampleWord(stem)) [rank, by] = [1, "name"];
    else if (parts.slice(0, -1).some(hasSampleWord)) [rank, by] = [2, "folder"];
    else continue;
    if (!best || rank < best.rank) best = { rank, hit: { path, by } };
  }
  return best?.hit ?? null;
}

/** A file that can be a sample at all (Word, Excel, PowerPoint or their templates). */
export function canBeSample(path: string) {
  return SAMPLE_EXT.includes(extensionOf(path));
}

/** DOCX, XLSX or PPTX: the format a sample or a library template gives the output. */
export function formatLabel(format: string | null | undefined) {
  return (format ?? "").toUpperCase();
}

export function libraryFormat(entry: LibraryTemplate) {
  return formatLabel(entry.format);
}

function listText(items: unknown, max = 6): string {
  const list = Array.isArray(items) ? items.map(String).filter(Boolean) : [];
  const shown = list.slice(0, max).join(", ");
  return list.length > max ? `${shown} … (+${list.length - max})` : shown;
}

const REFUSED_REASONS: Record<string, string> = {
  macros: "it contains macros",
  embedded_object: "it contains embedded objects",
  linked_content: "it links to content outside the file",
  external_data: "it refers to external data",
  unsafe_formula: "it has a formula that fetches or runs something",
  unsafe_field: "it has a Word field that fetches or runs something",
  pivot: "it has a pivot table",
  revisions: "it has tracked changes",
  comments: "it has comments",
  unsupported_content: "it has content the box does not read",
  picture_type: "it has a picture of an unsupported type",
  unsupported_layout: "its layout is not supported",
  broken: "it is damaged, gone or changed since it was stored",
  too_large: "it is too large",
};

const FALLBACK_REASONS: Record<string, string> = {
  nothing_to_fill: "the sample has no variable place to fill (it needs a header row with blank formatted rows under it, or cells the formulas read)",
  marking_failed: "the box could not tell which places of the sample change",
  fill_failed: "the box could not work out the values for the sample",
  layout_unsupported: "the sample's layout is not one the box can fill yet",
  range_not_resizable: "a data range of the sample cannot be resized safely",
  reference_not_rewritable: "a reference of the sample cannot be moved safely",
  mapping_failed: "the box could not match the task's tables to the sample",
  too_many_rows: "the result has more rows than a sample may take",
  sample_changed: "the sample changed while the task ran",
  no_layout: "the presentation has no layout with a title and a body",
  master_unsupported: "the presentation's master cannot be used as it is",
  master_invalid: "the presentation's master did not pass the safety check",
};

export type NoticeLine = { code: string; level: "info" | "warn"; text: string };

/** One notice of the filled sample in the user's language, or null for a code
 *  this UI does not know (it is not shown rather than shown as a raw code). */
export function noticeLine(notice: TemplateNotice, tm: Tm): NoticeLine | null {
  const code = notice.code;
  const reason = typeof notice.reason === "string" ? notice.reason : "";
  const line = (level: "info" | "warn", text: string): NoticeLine => ({ code, level, text });
  switch (code) {
    case "template_fill_off":
      return line(
        "warn",
        tm("Filling a sample is switched off on this box, so the task made its own report."),
      );
    case "template_unsupported_format":
      return line(
        "warn",
        tm(
          "A sample of this type ({format}) cannot be filled (only Word, Excel and PowerPoint), so the task made its own report.",
        ).replace("{format}", String(notice.format ?? "").toUpperCase() || "?"),
      );
    case "template_invalid":
      return line(
        "warn",
        tm(
          "The sample did not pass the box's safety check ({reason}), so it was not used and the task made its own report.",
        ).replace("{reason}", tm(REFUSED_REASONS[reason] ?? "it cannot be used")),
      );
    case "template_fallback":
      return line(
        "warn",
        tm("The sample could not be filled ({reason}), so the task made its own report.").replace(
          "{reason}",
          tm(FALLBACK_REASONS[reason] ?? "the box gave up on it"),
        ),
      );
    case "template_fill_failed":
      return line("warn", tm("The sample could not be filled, so the task made its own report."));
    case "template_time_limit":
      return line(
        "warn",
        tm(
          "Filling the sample did not finish within its time limit, so the task made its own report.",
        ),
      );
    case "input_cleared":
      return line(
        "info",
        tm("Input cells left empty because the task has no value for them: {cells}.").replace(
          "{cells}",
          listText(notice.cells),
        ),
      );
    case "column_cleared":
      return line(
        "info",
        tm("Columns left empty because the task has no matching data: {columns}.").replace(
          "{columns}",
          listText(notice.columns),
        ),
      );
    case "column_unclear":
      return line(
        "warn",
        tm(
          "It was not clear which of the task's data belongs in these columns, so they were left empty. Name the data in a refinement to fill them: {columns}.",
        ).replace("{columns}", listText(notice.columns)),
      );
    case "range_empty":
      return line(
        "warn",
        tm("A data range of the sample stays empty: the task has no rows for it."),
      );
    case "period_updated":
      return line(
        "info",
        tm("The period named in the sample's texts was changed to the new one: {cells}.").replace(
          "{cells}",
          listText(notice.cells),
        ),
      );
    case "period_unfilled":
      return line(
        "warn",
        tm(
          "The new period could not be told from the request or the data, so the earlier period's text was left open: {cells}.",
        ).replace("{cells}", listText(notice.cells)),
      );
    case "formulas_not_computed":
      return line(
        "info",
        tm(
          "{count} formulas were not computed here; Excel calculates them when the file is opened.",
        ).replace("{count}", String(notice.count ?? "")),
      );
    case "control_failed":
      return Array.isArray(notice.cells) && notice.cells.length
        ? line(
            "warn",
            tm(
              "A formula of the sample gives another figure than the task's own at: {cells}. Check them before using the file.",
            ).replace("{cells}", listText(notice.cells)),
          )
        : line(
            "warn",
            tm(
              "A value of the earlier period may still be in the document. Check it before using the file.",
            ),
          );
    case "slot_unfilled":
      return line(
        "warn",
        tm("Left open for you to fill in, as no value was found: {slots}.").replace(
          "{slots}",
          listText(notice.slots),
        ),
      );
    case "old_value_removed":
      return line(
        "warn",
        tm(
          "A value of the earlier period was replaced by a placeholder, as the sources do not support it: {slots}.",
        ).replace("{slots}", listText(notice.slots)),
      );
    case "name_not_found":
      return line(
        "warn",
        tm(
          "A name not found word for word in the sources or the company profile was left open: {slots}.",
        ).replace("{slots}", listText(notice.slots)),
      );
    case "assumed_input":
      return line(
        "warn",
        tm("No data was found in the files for these, so they were left open: {inputs}.").replace(
          "{inputs}",
          listText(notice.inputs),
        ),
      );
    case "company_filled":
      return line(
        "info",
        tm("From the company profile: {fields}.").replace("{fields}", listText(notice.fields)),
      );
    case "kept_from_sample":
      return line(
        "info",
        tm(
          "Kept word for word from the sample, as it is your own organisation's data or its maker: {slots}. Check it if it changed.",
        ).replace("{slots}", listText(notice.slots)),
      );
    case "company_party_uncertain":
      return line(
        "warn",
        tm(
          "Not filled from the company profile, as it is not clear which party is yours: {fields}.",
        ).replace("{fields}", listText(notice.fields)),
      );
    case "repeat_empty":
      return line(
        "warn",
        tm("No rows for the repeated part: {repeats}.").replace(
          "{repeats}",
          listText(notice.repeats),
        ),
      );
    case "slides_cut":
      return line(
        "warn",
        tm("Slides cut to keep the deck within its limit: {count}.").replace(
          "{count}",
          String(notice.count ?? ""),
        ),
      );
    case "rows_cut":
      return line(
        "warn",
        tm("Table rows not shown because the deck reached its slide limit: {count}.").replace(
          "{count}",
          String(notice.count ?? ""),
        ),
      );
    case "attached_template_removed":
      return line(
        "info",
        tm(
          "The sample was linked to an external Word template. The box never follows such a link, so it was removed from the file.",
        ),
      );
    default:
      return null;
  }
}

export function noticeLines(notices: TemplateNotice[], tm: Tm): NoticeLine[] {
  return notices.flatMap((notice) => {
    const line = noticeLine(notice, tm);
    return line ? [line] : [];
  });
}

/** The name a sample goes by in the lists and chips. */
export function sampleName(result: OfficeTemplateResult | null, fallback = ""): string {
  return result?.sample?.name || fallback;
}

/** A sample's file name from its path. */
export function pathName(path: string) {
  return path.replace(/\/+$/, "").split("/").pop() ?? path;
}
