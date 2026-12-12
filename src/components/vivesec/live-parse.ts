/* ============================================================================
 * LIVE ANSWER PARSING
 *
 * Every answer in the app comes from the AI Box adapter (there is no mock
 * data). The adapter's quick actions (adapter/llm.py TASK_INSTRUCTIONS) ask the
 * local model for a fixed section structure, so the UI can lift that structure
 * back out and render the real cards instead of a wall of text.
 *
 * Parsing is best-effort by design: the model is instructed to omit sections it
 * has no evidence for, so every parser may return null and the caller then
 * falls back to the plain answer card. Nothing here invents content.
 * ==========================================================================*/

export type ParsedAction = { text: string; assignee: string };
export type ParsedTask = { title: string; owner: string; status: string };
export type ParsedChartPoint = { label: string; value: number; display: string };
export type ParsedChart = { unit?: string; points: ParsedChartPoint[] };
export type ParsedSlide = {
  title: string;
  subtitle?: string;
  bullets: string[];
  chart?: ParsedChart;
};

/** C6 — the adapter appends the mandatory "Adatkontroll & Audit Info" footer to
 *  every displayed answer. Split it off so it can be rendered as a real footer
 *  block instead of raw markdown inside the answer body. */
export function splitAuditFooter(answer: string): { body: string; audit: string[] } {
  // 40/5 (AC8): the footer follows the last rule; an answer with a rule of its own
  // ("---" between its sections) showed the whole footer as raw English text.
  const i = answer.lastIndexOf("\n---\n**Adatkontroll");
  if (i < 0) return { body: answer, audit: [] };
  const tail = answer.slice(i + 5).trim();
  return {
    body: answer.slice(0, i).trimEnd(),
    audit: tail
      .split("\n")
      .slice(1)
      .map((l) => l.replace(/^\*\s*/, "").trim())
      .filter(Boolean),
  };
}

/** One line of the audit footer as the screen shows it (E62): the confidence and the
 *  profile have their own badges, the sources and the audit id get a label in the
 *  screen's language, and the band message loses its internal "[degraded: …]" codes. */
export type AuditLine = { kind: "sources" | "audit" | "sampling" | "note"; text: string };

/** 40/5 (AC8): the terms of the adapter's sampling line ("Sampling: temperature 0, seed
 *  4242; model calls: 2; 1 at temperature 0.3, seed 7"), each looked up on its own. */
export const SAMPLING_TERMS = /\b(model calls|temperature|seed|off|at)\b/g;

export function auditLines(lines: string[]): AuditLine[] {
  const out: AuditLine[] = [];
  for (const raw of lines) {
    const line = raw.replace(/\*\*/g, "").trim();
    if (!line || /^(confidence score|profile)\s*:/i.test(line)) continue;
    const sources = /^(?:felhasznált források\s*\(sources\)|sources)\s*:\s*(.*)$/i.exec(line);
    const audit = /^audit id\s*:\s*(.*)$/i.exec(line);
    const sampling = /^sampling\s*:\s*(.*)$/i.exec(line);
    if (sources) out.push({ kind: "sources", text: sources[1] });
    else if (audit) out.push({ kind: "audit", text: audit[1] });
    else if (sampling) out.push({ kind: "sampling", text: sampling[1] });
    else {
      const note = line.replace(/\s*\[degraded:[^\]]*\]/i, "").trim();
      if (note) out.push({ kind: "note", text: note });
    }
  }
  return out;
}

/** One block of a plain answer: the few markdown forms the box writes. */
export type AnswerBlock =
  | { kind: "text"; text: string }
  | { kind: "heading"; text: string }
  | { kind: "note"; text: string }
  | { kind: "list"; items: { text: string; depth: number }[] }
  | { kind: "table"; head: string[]; rows: string[][] }
  | { kind: "code"; text: string };

/** The cells of one markdown table row ("| a | b |"), line breaks as spaces. */
function tableCells(line: string): string[] {
  return line
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((c) => c.replace(/<br\s*\/?>/gi, " ").trim());
}

const TABLE_RULER = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;

/** A plain answer as blocks: "- " / "* " lists (indented items one level
 *  deeper), "> " notes (the box's own coverage and graph notes), "#"
 *  headings, pipe tables (a header row, a "---" ruler, rows) and "```" fenced
 *  code, kept as written. Any other line stays text with its line breaks;
 *  nothing is dropped, so the answer reads the same, just laid out. */
export function answerBlocks(body: string): AnswerBlock[] {
  const blocks: AnswerBlock[] = [];
  const lines = body.split("\n");
  for (let n = 0; n < lines.length; n++) {
    const line = lines[n].trimEnd();
    const last = blocks[blocks.length - 1];
    if (/^\s*```/.test(line)) {
      const code: string[] = [];
      let m = n + 1;
      while (m < lines.length && !/^\s*```/.test(lines[m])) code.push(lines[m++].trimEnd());
      blocks.push({ kind: "code", text: code.join("\n") });
      n = m;
      continue;
    }
    if (line.includes("|") && n + 1 < lines.length && line.trim().length > 1) {
      const ruler = lines[n + 1];
      const head = tableCells(line);
      if (TABLE_RULER.test(ruler) && ruler.includes("|") && head.length >= 2) {
        const rows: string[][] = [];
        let m = n + 2;
        while (m < lines.length && lines[m].includes("|") && lines[m].trim()) {
          const cells = tableCells(lines[m]);
          rows.push(head.map((_, i) => cells[i] ?? ""));
          m++;
        }
        blocks.push({ kind: "table", head, rows });
        n = m - 1;
        continue;
      }
    }
    const item = /^(\s*)[-*•]\s+(.*)$/.exec(line);
    const note = /^\s*>\s?(.*)$/.exec(line);
    const heading = /^\s*#{1,4}\s+(.*)$/.exec(line);
    if (item) {
      const entry = { text: item[2].trim(), depth: item[1].length >= 2 ? 1 : 0 };
      if (last?.kind === "list") last.items.push(entry);
      else blocks.push({ kind: "list", items: [entry] });
    } else if (note) {
      if (last?.kind === "note") last.text += "\n" + note[1];
      else blocks.push({ kind: "note", text: note[1] });
    } else if (heading) {
      blocks.push({ kind: "heading", text: heading[1].trim() });
    } else if (last?.kind === "text") {
      last.text += "\n" + line;
    } else if (line.trim()) {
      blocks.push({ kind: "text", text: line });
    }
  }
  return blocks
    .map((b) => (b.kind === "text" || b.kind === "note" ? { ...b, text: b.text.trim() } : b))
    .filter((b) => b.kind === "list" || b.kind === "table" || b.text.length > 0);
}

/** One run of inline text: plain, bold, italic or code. */
export type InlineSpan = { kind: "text" | "bold" | "italic" | "code"; text: string };

const INLINE_MARKS =
  /\*\*([^*]+)\*\*|`([^`]+)`|__([^_]+)__|\*([^*\s](?:[^*]*[^*\s])?)\*|_([^_\s](?:[^_]*[^_\s])?)_/g;
const WORD = /[\p{L}\p{N}_]/u;

/** The inline markdown the box's answers use (`**bold**`, `*italic*`, `` `code` ``,
 *  `__bold__`, `_italic_`) as spans, with the signs left out. Single `*` / `_` and
 *  `__` only count at a word edge, so "2*3", "snake_case" and "UC04__partner" stay
 *  as written. */
export function inlineSpans(text: string): InlineSpan[] {
  const spans: InlineSpan[] = [];
  let from = 0;
  INLINE_MARKS.lastIndex = 0;
  for (let m = INLINE_MARKS.exec(text); m; m = INLINE_MARKS.exec(text)) {
    const start = m.index;
    const end = start + m[0].length;
    const mark = m[0].startsWith("**") || m[0].startsWith("__") ? m[0].slice(0, 2) : m[0][0];
    if (mark === "__" || mark === "_" || mark === "*") {
      const before = start > 0 ? text[start - 1] : "";
      const after = end < text.length ? text[end] : "";
      const edge = (c: string) => !c || !(WORD.test(c) || c === mark[0]);
      if (!edge(before) || !edge(after)) {
        INLINE_MARKS.lastIndex = start + 1;
        continue;
      }
    }
    if (start > from) spans.push({ kind: "text", text: text.slice(from, start) });
    if (mark === "**" || mark === "__") spans.push({ kind: "bold", text: m[1] ?? m[3] });
    else if (mark === "`") spans.push({ kind: "code", text: m[2] });
    else spans.push({ kind: "italic", text: m[4] ?? m[5] });
    from = end;
  }
  if (from < text.length) spans.push({ kind: "text", text: text.slice(from) });
  return spans;
}

/** A run of answer text: plain text, or a group of the box's source markers
 *  ("[#2]", "[#1][#3]", "[#1, #2]", "[#1]-[#3]") as the source numbers they point to. */
export type CitePart = { kind: "text"; text: string } | { kind: "cite"; refs: number[] };

const CITE_MARK = String.raw`\[#\d+(?:[ \t]*[,;\-–][ \t]*#?\d+)*\]`;
// "[#1]-[#3]" and "[#2-#4]" name the sources from the first to the last (35/4).
const CITE_RUN = new RegExp(String.raw`[ \t]*${CITE_MARK}(?:[ \t]*[-–]?[ \t]*${CITE_MARK})*[ \t]*`, "g");
const MAX_RANGE = 10;
const CLOSING = /^[.,;:!?)\]}»”’…]/;
// A marker the text uses as a word, with its ending ("a [#2]-ben"): the ending
// stays on the marker (X45).
const ENDING = /^-\p{L}/u;

/** The source numbers a run of markers names, a dash between two numbers as the
 *  range from one to the other ("[#1]-[#3]" -> 1, 2, 3). */
function citeRefs(run: string): number[] {
  const refs: number[] = [];
  let ranged = false;
  for (const tok of run.match(/\d+|[-–]/g) ?? []) {
    if (tok === "-" || tok === "–") {
      ranged = refs.length > 0;
      continue;
    }
    const n = Number(tok);
    const last = refs[refs.length - 1];
    if (ranged && last < n && n <= last + MAX_RANGE) {
      for (let r = last + 1; r < n; r++) refs.push(r);
    }
    refs.push(n);
    ranged = false;
  }
  return [...new Set(refs)];
}

/** The source markers of a text split out of it. The spaces around a marker
 *  go with it, and one space comes back only where the marker stood between
 *  two words, so the text parts joined read as if the markers were never
 *  written ("a [#1]." -> "a.", "a [#1] b" -> "a b"). A marker with an ending
 *  keeps the space before it and its ending ("a [#2]-ben" -> "a ", [2], "-ben"). */
export function citationParts(text: string): CitePart[] {
  const parts: CitePart[] = [];
  const pushText = (t: string) => {
    if (!t) return;
    const last = parts[parts.length - 1];
    if (last?.kind === "text") last.text += t;
    else parts.push({ kind: "text", text: t });
  };
  let from = 0;
  CITE_RUN.lastIndex = 0;
  for (let m = CITE_RUN.exec(text); m; m = CITE_RUN.exec(text)) {
    const start = m.index;
    const end = start + m[0].length;
    pushText(text.slice(from, start));
    const before = text.slice(0, start);
    const after = text.slice(end);
    const lead = /^[ \t]/.test(m[0]);
    const refs = citeRefs(m[0]);
    if (ENDING.test(after) && !/[ \t]$/.test(m[0])) {
      if (lead && before && !before.endsWith("\n")) pushText(" ");
      parts.push({ kind: "cite", refs });
      from = end;
      continue;
    }
    parts.push({ kind: "cite", refs });
    const space =
      (lead || /[ \t]$/.test(m[0])) &&
      (before ? !before.endsWith("\n") : lead) &&
      !!after &&
      !after.startsWith("\n") &&
      !CLOSING.test(after);
    if (space) pushText(" ");
    from = end;
  }
  pushText(text.slice(from));
  return parts;
}

/** An answer as the text to read out loud: the markdown signs left out, a
 *  table read row by row ("Task: x. Owner: y.") and the box's "> " notes and
 *  headings as plain sentences. */
export function speakableText(body: string): string {
  const plain = (s: string) =>
    s
      .replace(/\*\*|__|`/g, "")
      .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
      .replace(/<br\s*\/?>/gi, ", ")
      .trim();
  const out: string[] = [];
  for (const b of answerBlocks(body)) {
    if (b.kind === "list") {
      for (const item of b.items) out.push(plain(item.text));
    } else if (b.kind === "table") {
      for (const row of b.rows) {
        out.push(
          row
            .map((cell, i) => (cell && b.head[i] ? `${plain(b.head[i])}: ${plain(cell)}.` : ""))
            .filter(Boolean)
            .join(" "),
        );
      }
    } else {
      out.push(plain(b.text));
    }
  }
  return out.filter(Boolean).join("\n");
}

/** The value an ask-back option sends back: its name without the details in
 *  parentheses ("Nagy Balázs (Inmate, 10 documents)" -> "Nagy Balázs"). */
export function optionValue(option: string): string {
  return (
    option
      .replace(/\*\*/g, "")
      .replace(/\s*\([^()]*\)\s*$/, "")
      .trim() || option
  );
}

/** Strip markdown chrome the model tends to add around a heading or bullet. */
function clean(line: string): string {
  // Bold markers come off first: on "**1. Key achievements**" the numbering
  // would otherwise survive and the section heading would not be recognised.
  return line
    .replace(/\*\*/g, "")
    .replace(/^\s*[#>]+\s*/, "")
    .replace(/^\s*[-*•]\s+/, "")
    .replace(/^\s*\d+[.)]\s+/, "")
    .trim();
}

function isBullet(line: string): boolean {
  return /^\s*([-*•]\s+|\d+[.)]\s+)/.test(line);
}

/**
 * Split an answer into the numbered sections the task instruction asked for.
 * A section starts at a line whose cleaned text begins with one of `titles`
 * (case-insensitive prefix match). The task instructions number their sections
 * ("1. Meeting details"), and models routinely put the first content on the
 * same line ("1. **Project health status**: On Track — ..."), so the heading
 * remainder is kept as the section's first content line.
 */
function sections(answer: string, titles: string[]): Record<string, string[]> {
  const out: Record<string, string[]> = {};
  let current: string | null = null;
  for (const raw of answer.split("\n")) {
    const cleaned = clean(raw);
    const lower = cleaned.toLowerCase();
    const hit = titles.find((t) => lower.startsWith(t.toLowerCase()));
    if (hit) {
      current = hit;
      out[hit] = [];
      const rest = cleaned.slice(hit.length).replace(/^[\s:.\-–—]+/, "").trim();
      if (rest) out[hit].push(rest);
      continue;
    }
    if (current) out[current].push(raw);
  }
  return out;
}

function bulletsOf(lines: string[] | undefined, limit = 8): string[] {
  if (!lines) return [];
  return lines
    .filter((l) => isBullet(l) && clean(l).length > 1)
    .map((l) => clean(l))
    // Drop pure sub-headers ("Pending:", "Achieved:") that carry no content.
    .filter((l) => !/^[\w\s]{1,20}:$/.test(l))
    .slice(0, limit);
}

function textOf(lines: string[] | undefined): string {
  return (lines ?? []).join("\n").trim();
}

/** Pipe-separated rows ("Task | Owner | Deadline") inside a section. */
function pipeRows(lines: string[] | undefined): string[][] {
  if (!lines) return [];
  return lines
    .map((l) => clean(l))
    .filter((l) => l.includes("|"))
    .map((l) => l.split("|").map((c) => c.trim()))
    .filter((cells) => cells.length >= 2 && cells[0].length > 0)
    // Drop markdown table rulers ("--- | --- | ---") and header rows.
    .filter((cells) => !cells.every((c) => /^:?-{2,}:?$/.test(c)));
}

/* ---------------------------------------------------------------- summary --*/
export type ParsedSummary = {
  bullets: string[];
  actions: ParsedAction[];
  email: string;
};

export function parseSummary(answer: string): ParsedSummary | null {
  const s = sections(answer, [
    "meeting details",
    "executive summary",
    "action items",
    "follow-up email",
  ]);
  const bullets = bulletsOf(s["executive summary"]);
  const actions: ParsedAction[] = pipeRows(s["action items"]).map((cells) => ({
    text: cells[0],
    assignee: cells[1] || "?",
  }));
  const email = textOf(s["follow-up email"]);
  if (!bullets.length && !actions.length && !email) return null;
  return { bullets, actions, email };
}

/* ----------------------------------------------------------------- report --*/
export type ParsedReport = {
  metrics: { label: string; value: string }[];
  tasks: ParsedTask[];
  /** Sections that did not fit the card, rendered as the report narrative. */
  narrative: string[];
};

export function parseReport(answer: string): ParsedReport | null {
  const s = sections(answer, [
    "weekly progress overview",
    "key achievements",
    "bottlenecks",
    "strategic next-step",
    "key events",
  ]);
  const achievements = bulletsOf(s["key achievements"]);
  const blockers = bulletsOf(s["bottlenecks"]);
  const next = bulletsOf(s["strategic next-step"]);
  const events = bulletsOf(s["key events"]);
  if (!achievements.length && !blockers.length && !next.length) return null;
  return {
    metrics: [],
    tasks: [
      ...achievements.map((t) => ({ title: t, owner: "✓", status: "Done" })),
      ...blockers.map((t) => ({ title: t, owner: "!", status: "At Risk" })),
      ...next.map((t) => ({ title: t, owner: "→", status: "On Track" })),
    ],
    narrative: [textOf(s["weekly progress overview"]), ...events].filter(Boolean),
  };
}

/* --------------------------------------------------------------- tracking --*/
export type ParsedTracking = {
  health: "On Track" | "At Risk" | "Delayed" | null;
  healthNote: string;
  milestones: string[];
  tasks: ParsedTask[];
};

export function parseTracking(answer: string): ParsedTracking | null {
  const s = sections(answer, [
    "project health status",
    "milestones",
    "active task tracker",
  ]);
  const healthText = textOf(s["project health status"]);
  const health =
    /delayed/i.test(healthText) ? "Delayed"
      : /at risk/i.test(healthText) ? "At Risk"
        : /on track/i.test(healthText) ? "On Track"
          : null;
  const tasks: ParsedTask[] = pipeRows(s["active task tracker"]).map((cells) => ({
    title: cells[0],
    owner: cells[1] || "?",
    status: cells[2] || "Pending",
  }));
  const milestones = bulletsOf(s["milestones"], 10);
  if (!health && !tasks.length && !milestones.length) return null;
  return { health, healthNote: healthText, milestones, tasks };
}

/* ----------------------------------------------------------- presentation --*/
/**
 * "Slide N: <headline>" blocks with labelled lines ("Core message: …") below.
 * Everything after the title becomes the slide's bullet list, so nothing the
 * model grounded in CONTEXT is dropped.
 */
/** The model labels each line ("**Core Message:** …"); the card shows the value. */
const SLIDE_LABEL =
  /^\*{0,2}(title|subtitle|core message|key message|message|suggested visuals?(?:\s*[/&]\s*data points?)?|visuals?(?:\s*[/&]\s*data points?)?|data points?)\*{0,2}\s*[:\-–]\s*/i;
/** Placeholder values the task instruction tells the model to write. */
const SLIDE_EMPTY = /^(none|none specified|n\/a|not specified|\?|-)\.?$/i;
/** A bare column name from the instruction, echoed instead of real content. */
const SLIDE_TEMPLATE_CELL =
  /^(?:slide\s*)?(?:title|subtitle|core message|key message|message|suggested visuals?(?:\s*[/&]\s*data points?)?|visuals?(?:\s*[/&]\s*data points?)?|data points?)$/i;
/** The optional plottable data line: "Chart: Q1 = 13.2 | Q2 = 14.7 | unit: EUR million". */
const CHART_LINE = /^chart\s*[:\-–]\s*(.+)$/i;
/** The model likes to announce the data line with an empty label line first. */
const CHART_HEADER = /^chart\s*[:\-–]?\s*$/i;
const CHART_KIND_CELL = /^(bar|column|bar chart|column chart|chart)$/i;

/** First number in a cell ("EUR 14.7 million" -> 14.7), EU and US decimals. */
function chartValue(text: string): number | null {
  const m = /-?\d[\d\s.,]*/.exec(text);
  if (!m) return null;
  let raw = m[0].replace(/\s/g, "").replace(/[.,]+$/, "");
  // "1.234,5" is EU grouping, "1,234.5" and "14.7" are not.
  if (/,\d{1,2}$/.test(raw)) raw = raw.replace(/\./g, "").replace(",", ".");
  else raw = raw.replace(/,/g, "");
  const n = Number(raw);
  return Number.isFinite(n) ? n : null;
}

/**
 * The model only emits this line when CONTEXT holds comparable figures, and
 * the adapter has already checked every digit against CONTEXT — so a chart is
 * plotted from grounded numbers or not at all.
 */
export function parseChart(line: string): ParsedChart | null {
  const m = CHART_LINE.exec(line.replace(/\*\*/g, "").trim());
  if (!m) return null;
  let unit: string | undefined;
  const points: ParsedChartPoint[] = [];
  for (const cell of m[1].split("|").map((c) => c.trim())) {
    if (!cell || CHART_KIND_CELL.test(cell)) continue;
    const u = /^unit\s*[:=]\s*(.+)$/i.exec(cell);
    if (u) {
      unit = u[1].trim();
      continue;
    }
    const kv = /^(.+?)\s*[=:]\s*(.+)$/.exec(cell);
    if (!kv) continue;
    const display = kv[2].trim();
    // "Q4 2025 = 99." — the generation cap cut the number in half; 99 would
    // be a plausible but wrong bar.
    if (/\d[.,]\s*$/.test(display)) continue;
    const value = chartValue(display);
    if (value === null) continue;
    points.push({ label: kv[1].trim(), value, display });
  }
  return points.length >= 2 ? { unit, points: points.slice(0, 8) } : null;
}

export function parseSlides(answer: string): ParsedSlide[] | null {
  const slides: ParsedSlide[] = [];
  const re = /^\s*(?:[#*\-\s]*)slide\s*(\d+)\s*[:.\-–]\s*(.+)$/i;
  const lines = answer.split("\n");
  for (let i = 0; i < lines.length; i++) {
    const m = re.exec(clean(lines[i]).length ? lines[i] : "");
    if (!m) continue;
    const cells = m[2].split("|").map((c) => c.replace(/\*\*/g, "").trim());
    let title = cells.shift() ?? "";
    const raw = cells.filter(Boolean);
    // A slide block may continue on the following bullet lines.
    for (let j = i + 1; j < lines.length && raw.length < 8; j++) {
      if (re.test(lines[j])) break;
      if (!isBullet(lines[j])) {
        const plain = clean(lines[j]);
        if (plain === "") continue;
        // The model does not always bullet the labelled lines it was asked for.
        if (!SLIDE_LABEL.test(plain) && !CHART_LINE.test(plain)) break;
        raw.push(plain);
        continue;
      }
      raw.push(clean(lines[j]));
    }
    let subtitle: string | undefined;
    let labelledTitle: string | undefined;
    let chart: ParsedChart | undefined;
    const bullets: string[] = [];
    for (const line of raw) {
      if (CHART_HEADER.test(line)) continue;
      if (!chart) {
        const plot = parseChart(line);
        if (plot) {
          chart = plot;
          continue;
        }
      }
      const label = SLIDE_LABEL.exec(line);
      const value = label ? line.slice(label[0].length).trim() : line;
      if (!value || SLIDE_EMPTY.test(value)) continue;
      if (!label && SLIDE_TEMPLATE_CELL.test(value)) continue;
      const kind = label?.[1].toLowerCase();
      if (kind === "title" && !labelledTitle) {
        labelledTitle = value;
        continue;
      }
      if (kind === "subtitle" && !subtitle) {
        subtitle = value;
        continue;
      }
      bullets.push(value);
    }
    if (!title || SLIDE_TEMPLATE_CELL.test(title)) {
      // The model often echoes the instruction's column name ("Slide 1: Title")
      // and puts the real headline on the "Title:" line below it.
      title = labelledTitle ?? bullets.shift() ?? "";
    } else if (labelledTitle && !subtitle && labelledTitle.toLowerCase() !== title.toLowerCase()) {
      subtitle = labelledTitle;
    }
    if (title) slides.push({ title, subtitle, bullets: bullets.slice(0, 6), chart });
  }
  const merged = mergeContinuedSlides(slides);
  return merged.length >= 2 ? merged : null;
}

/** "… (continued)" repeats of the previous headline, each re-charting the same
 *  series with one more point. Asking the model not to do it does not stick, so
 *  the repeats are folded back into one slide with the fullest chart. */
const CONTINUED_TITLE =
  /\s*[([]?\s*(continued|cont\.?|folytatás|part\s*\d+|\d+\s*\/\s*\d+)\s*[)\]]?\s*$/i;

function mergeContinuedSlides(slides: ParsedSlide[]): ParsedSlide[] {
  const base = (t: string) => t.replace(CONTINUED_TITLE, "").trim();
  const merged: ParsedSlide[] = [];
  for (const slide of slides) {
    const prev = merged[merged.length - 1];
    if (prev && base(prev.title).toLowerCase() === base(slide.title).toLowerCase()) {
      prev.title = base(prev.title);
      prev.subtitle = prev.subtitle ?? slide.subtitle;
      for (const b of slide.bullets) {
        if (prev.bullets.length < 6 && !prev.bullets.includes(b)) prev.bullets.push(b);
      }
      if (slide.chart && (!prev.chart || slide.chart.points.length > prev.chart.points.length)) {
        prev.chart = slide.chart;
      }
      continue;
    }
    merged.push(slide);
  }
  return merged;
}

/* ------------------------------------------------------------------- memo --*/
/** The memo card renders the body verbatim; only the title is lifted out. */
export function parseMemoTitle(answer: string): string | null {
  for (const raw of answer.split("\n")) {
    const line = clean(raw);
    if (!line) continue;
    if (/^(background|the issue)/i.test(line)) return null;
    return line.length > 90 ? null : line;
  }
  return null;
}
