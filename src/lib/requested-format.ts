/** The output format a request names ("PDF-ben", "in Excel", "als Word"), or null. Used only
 *  to preselect that format where a result is saved; the user can still pick another. */
export type RequestedFormat = "pdf" | "xlsx" | "docx" | "pptx";

const PATTERNS: [RequestedFormat, RegExp][] = [
  ["pdf", /\bpdf\b/],
  ["xlsx", /\bxlsx?\b|\bexcel/],
  [
    "docx",
    /\bdocx?\b|\bword(?:-?(?:ben|be|kent))\b|\bword[- ](?:document|dokumentum|dokument|datei|file|fajl|fil)\b|\b(?:in|als|som|i) word\b/,
  ],
  ["pptx", /\bpptx?\b|powerpoint|prezentacio|praesentation|presentation|præsentation/],
];

function fold(text: string): string {
  return text
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/ø/g, "o")
    .toLowerCase();
}

/** The format named first in the request. */
export function requestedFormat(text: string | undefined | null): RequestedFormat | null {
  const folded = fold(text ?? "");
  let best: { at: number; format: RequestedFormat } | null = null;
  for (const [format, pattern] of PATTERNS) {
    const at = folded.search(pattern);
    if (at >= 0 && (!best || at < best.at)) best = { at, format };
  }
  return best ? best.format : null;
}

/** Whether a markdown answer holds a table (a header row with its rule line). */
export function hasMarkdownTable(text: string | undefined | null): boolean {
  return /^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$/m.test(text ?? "");
}
