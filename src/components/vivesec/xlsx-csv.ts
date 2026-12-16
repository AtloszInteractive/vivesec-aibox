// A large Excel workbook travels as delimited text. The tile's frame socket does not
// carry a request of several megabytes, and a workbook cannot be cut into records the
// way import-parts.ts cuts a CSV, so the browser reads the workbook's one sheet with
// data into a ";" separated UTF-8 CSV. The cells are written as the graph service
// reads the workbook itself (table_formats.xlsx: openpyxl, read-only, data_only):
// the cached value of a formula, a date-formatted number as its ISO date, a number
// as Python prints it. Whatever it would not read the same way (several sheets with
// data, a duration format, a zip64 or encrypted package, a browser without
// DecompressionStream) gives null, and the workbook then goes as it is.

type ByteStream = ReadableStream<Uint8Array<ArrayBuffer>>;
type Entry = { method: number; flags: number; size: number; offset: number };

class Unsupported extends Error {}

const NS = "(?:[A-Za-z_][\\w.-]*:)?";

function u16(b: Uint8Array, i: number): number {
  return b[i] | (b[i + 1] << 8);
}

function u32(b: Uint8Array, i: number): number {
  return (b[i] | (b[i + 1] << 8) | (b[i + 2] << 16)) + b[i + 3] * 0x1000000;
}

function zipEntries(bytes: Uint8Array): Map<string, Entry> {
  let eocd = -1;
  for (let i = bytes.length - 22; i >= Math.max(0, bytes.length - 22 - 0xffff); i--) {
    if (u32(bytes, i) === 0x06054b50) {
      eocd = i;
      break;
    }
  }
  if (eocd < 0) throw new Unsupported("not a zip package");
  const count = u16(bytes, eocd + 10);
  let p = u32(bytes, eocd + 16);
  if (count === 0xffff || p === 0xffffffff) throw new Unsupported("zip64");
  const names = new TextDecoder();
  const out = new Map<string, Entry>();
  for (let k = 0; k < count; k++) {
    if (p + 46 > bytes.length || u32(bytes, p) !== 0x02014b50)
      throw new Unsupported("broken central directory");
    const size = u32(bytes, p + 20);
    const offset = u32(bytes, p + 42);
    if (size === 0xffffffff || offset === 0xffffffff) throw new Unsupported("zip64");
    const nameLength = u16(bytes, p + 28);
    const name = names.decode(bytes.subarray(p + 46, p + 46 + nameLength));
    out.set(name.toLowerCase(), {
      method: u16(bytes, p + 10),
      flags: u16(bytes, p + 8),
      size,
      offset,
    });
    p += 46 + nameLength + u16(bytes, p + 30) + u16(bytes, p + 32);
  }
  return out;
}

function partStream(bytes: Uint8Array, entry: Entry): ByteStream {
  if (entry.flags & 1) throw new Unsupported("encrypted package");
  const o = entry.offset;
  if (o + 30 > bytes.length || u32(bytes, o) !== 0x04034b50)
    throw new Unsupported("broken local header");
  const start = o + 30 + u16(bytes, o + 26) + u16(bytes, o + 28);
  const stream = new Blob([bytes.slice(start, start + entry.size)]).stream();
  if (entry.method === 0) return stream;
  if (entry.method === 8) return stream.pipeThrough(new DecompressionStream("deflate-raw"));
  throw new Unsupported("compression method " + entry.method);
}

async function* textChunks(stream: ByteStream): AsyncGenerator<string> {
  const reader = stream.pipeThrough(new TextDecoderStream()).getReader();
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    if (value) yield value;
  }
}

async function wholeText(stream: ByteStream): Promise<string> {
  let text = "";
  for await (const chunk of textChunks(stream)) text += chunk;
  return text;
}

/** The `<tag …>…</tag>` and `<tag …/>` elements of a streamed part, in order
 *  (any namespace prefix; the tag does not nest in itself). */
async function* elements(stream: ByteStream, tag: string): AsyncGenerator<string> {
  const open = new RegExp(`<(${NS})${tag}(?=[\\s/>])`, "g");
  let buf = "";
  for await (const chunk of textChunks(stream)) {
    buf += chunk;
    let pos = 0;
    for (;;) {
      open.lastIndex = pos;
      const m = open.exec(buf);
      if (!m) {
        // Keep what may be the start of a tag cut by the chunk.
        pos = Math.max(pos, buf.length - 128);
        break;
      }
      const gt = buf.indexOf(">", m.index);
      if (gt < 0) {
        pos = m.index;
        break;
      }
      if (buf[gt - 1] === "/") {
        yield buf.slice(m.index, gt + 1);
        pos = gt + 1;
        continue;
      }
      const close = `</${m[1]}${tag}>`;
      const end = buf.indexOf(close, gt);
      if (end < 0) {
        pos = m.index;
        break;
      }
      yield buf.slice(m.index, end + close.length);
      pos = end + close.length;
    }
    buf = buf.slice(pos);
  }
}

function unescapeXml(text: string): string {
  if (!text.includes("&")) return text;
  return text.replace(/&(#x[0-9a-fA-F]+|#\d+|lt|gt|amp|quot|apos);/g, (_, e: string) => {
    if (e[0] === "#")
      return String.fromCodePoint(e[1] === "x" ? parseInt(e.slice(2), 16) : parseInt(e.slice(1)));
    return { lt: "<", gt: ">", amp: "&", quot: '"', apos: "'" }[e] ?? "";
  });
}

function attrs(startTag: string): Map<string, string> {
  const out = new Map<string, string>();
  for (const m of startTag.matchAll(/\s([\w.:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')/g))
    out.set(m[1], unescapeXml(m[2] ?? m[3] ?? ""));
  return out;
}

function startTags(xml: string, tag: string): Map<string, string>[] {
  return [...xml.matchAll(new RegExp(`<${NS}${tag}(?=[\\s/>])[^>]*>`, "g"))].map((m) =>
    attrs(m[0]),
  );
}

/** Text of a string item (`<si>`, `<is>`) as openpyxl's Text.content: its plain
 *  and run texts, without the phonetic runs. */
function itemText(xml: string): string {
  const plain = xml.replace(new RegExp(`<${NS}rPh\\b[\\s\\S]*?</${NS}rPh>`, "g"), "");
  let out = "";
  for (const m of plain.matchAll(new RegExp(`<${NS}t(?:\\s[^>]*)?>([\\s\\S]*?)</${NS}t>`, "g")))
    out += unescapeXml(m[1]);
  return out;
}

// -- dates, as openpyxl reads a date-formatted number ----------------------------------

const DATE_BUILTINS = new Set([14, 15, 16, 17, 18, 19, 20, 21, 22, 45, 46, 47]);
const DURATION_BUILTINS = new Set([46]);
const LITERAL_OR_LOCALE = /".*?"|\[(?!hh?\]|mm?\]|ss?\])[^\]]*\]/g;
const DURATION = /\[hh?\](:mm(:ss(\.0*)?)?)?|\[mm?\](:ss(\.0*)?)?|\[ss?\](\.0*)?/i;

function isDateFormat(code: string): boolean {
  // A date letter not escaped by "_" or "\" (no lookbehind: older browsers lack it).
  const fmt = code.split(";")[0].replace(LITERAL_OR_LOCALE, "");
  for (let i = 0; i < fmt.length; i++)
    if ("dmhysDMHYS".includes(fmt[i]) && (i === 0 || (fmt[i - 1] !== "_" && fmt[i - 1] !== "\\")))
      return true;
  return false;
}

function isDurationFormat(code: string): boolean {
  return DURATION.test(code.split(";")[0]);
}

function roundHalfEven(x: number): number {
  const r = Math.round(x);
  return Math.abs(x % 1) === 0.5 && r % 2 !== 0 ? r - 1 : r;
}

const pad = (n: number, width = 2) => String(n).padStart(width, "0");

function excelDate(value: number, date1904: boolean): string {
  const day = Math.floor(value);
  const ms = roundHalfEven((value - day) * 86400 * 1000);
  if (value >= 0 && value < 1 && ms < 86400000) {
    const s = Math.floor(ms / 1000);
    const micro = (ms % 1000) * 1000;
    const hms = `${pad(Math.floor(s / 3600))}:${pad(Math.floor(s / 60) % 60)}:${pad(s % 60)}`;
    return micro ? `${hms}.${pad(micro, 6)}` : hms;
  }
  const shifted = value > 0 && value < 60 && !date1904 ? day + 1 : day;
  const epoch = date1904 ? Date.UTC(1904, 0, 1) : Date.UTC(1899, 11, 30);
  const at = new Date(epoch + shifted * 86400000 + ms);
  const year = at.getUTCFullYear();
  if (!(year >= 1 && year <= 9999)) return "#VALUE!";
  return `${pad(year, 4)}-${pad(at.getUTCMonth() + 1)}-${pad(at.getUTCDate())}`;
}

/** A float as Python's str(): the shortest digits, an exponent below 1e-4. */
function pyFloat(f: number): string {
  if (Number.isNaN(f)) return "nan";
  if (!Number.isFinite(f)) return f > 0 ? "inf" : "-inf";
  if (Number.isInteger(f)) return BigInt(f).toString();
  if (Math.abs(f) < 1e-4) {
    const [mantissa, exp] = f.toExponential().split("e");
    const e = Number(exp);
    return `${mantissa}e${e < 0 ? "-" : "+"}${pad(Math.abs(e))}`;
  }
  return String(f);
}

// -- the workbook ----------------------------------------------------------------------

type Styles = { dates: Set<number>; durations: Set<number> };

function readStyles(xml: string): Styles {
  const custom = new Map<number, string>();
  for (const a of startTags(xml, "numFmt"))
    custom.set(Number(a.get("numFmtId")), a.get("formatCode") ?? "");
  const block = new RegExp(`<${NS}cellXfs\\b[\\s\\S]*?</${NS}cellXfs>`).exec(xml)?.[0] ?? "";
  const dates = new Set<number>();
  const durations = new Set<number>();
  startTags(block, "xf").forEach((a, i) => {
    const id = Number(a.get("numFmtId") ?? 0);
    const code = custom.get(id);
    if (code !== undefined ? isDateFormat(code) : DATE_BUILTINS.has(id)) dates.add(i);
    if (code !== undefined ? isDurationFormat(code) : DURATION_BUILTINS.has(id)) durations.add(i);
  });
  return { dates, durations };
}

function relations(xml: string): Map<string, { type: string; target: string }> {
  const out = new Map<string, { type: string; target: string }>();
  for (const a of startTags(xml, "Relationship"))
    out.set(a.get("Id") ?? "", { type: a.get("Type") ?? "", target: a.get("Target") ?? "" });
  return out;
}

function resolve(base: string, target: string): string {
  const parts = target.startsWith("/") ? [] : base.split("/").slice(0, -1);
  for (const p of target.replace(/^\/+/, "").split("/")) {
    if (p === "..") parts.pop();
    else if (p && p !== ".") parts.push(p);
  }
  return parts.join("/");
}

function relsOf(path: string): string {
  const i = path.lastIndexOf("/");
  return `${path.slice(0, i + 1)}_rels/${path.slice(i + 1)}.rels`;
}

function columnOf(ref: string): number {
  let col = 0;
  for (const ch of ref) {
    const c = ch.toUpperCase().charCodeAt(0);
    if (c < 65 || c > 90) break;
    col = col * 26 + (c - 64);
  }
  return col;
}

type Sheet = { lines: string[]; rows: number };

const CELL = new RegExp(`<${NS}c(?=[\\s/>])([^>]*?)(?:/>|>([\\s\\S]*?)</${NS}c>)`, "g");
const VALUE = new RegExp(`<${NS}v(?:\\s[^>]*)?>([\\s\\S]*?)</${NS}v>`);
const INLINE = new RegExp(`<${NS}is(?=[\\s/>])[\\s\\S]*?</${NS}is>`);

function csvField(value: string, sep: string): string {
  return value.includes(sep) || /["\r\n]/.test(value) ? `"${value.replace(/"/g, '""')}"` : value;
}

/** The separator delimited() in table_formats.py picks for this header line. */
function separatorFor(header: string[]): string | null {
  for (const sep of [";", "\t", ","]) {
    const line = header.map((h) => csvField(h, sep)).join(sep);
    const count = (s: string) => line.split(s).length - 1;
    const mine = count(sep);
    const best = Math.max(count(";"), count("\t"), count(","));
    const first = [";", "\t", ","].find((s) => count(s) === best);
    if (mine >= 1 && first === sep) return sep;
  }
  return null;
}

/** The sheet as CSV bytes, written row by row (a register of 100 000+ rows held as
 *  cell strings takes hundreds of MB); null when it has no data. `probe`: only
 *  whether it has data. The separator comes from the header, its first data row. */
async function readSheet(
  stream: ByteStream,
  shared: string[],
  styles: Styles,
  date1904: boolean,
  probe = false,
): Promise<Uint8Array<ArrayBuffer> | null> {
  const encoder = new TextEncoder();
  const chunks: Uint8Array[] = [];
  let batch = "";
  let sep = "";
  let last = 0;
  let rowNumber = 0;
  for await (const row of elements(stream, "row")) {
    const start = row.slice(0, row.indexOf(">") + 1);
    const r = attrs(start).get("r");
    rowNumber = r ? Number(r) : rowNumber + 1;
    const cells: string[] = [];
    let col = 0;
    for (const m of row.slice(start.length).matchAll(CELL)) {
      const a = attrs(m[1]);
      const ref = a.get("r");
      col = ref ? columnOf(ref) : col + 1;
      const value = cellValue(a, m[2] ?? "", shared, styles, date1904);
      while (cells.length < col - 1) cells.push("");
      cells[col - 1] = value;
    }
    if (!cells.some((c) => /\S/.test(c))) continue;
    if (!sep) {
      if (probe) return new Uint8Array(0);
      sep = separatorFor(cells) ?? "";
      if (!sep) throw new Unsupported("no separator for the header");
    } else {
      // A row left out (empty) stays an empty line, so a row number the box names
      // counts the same lines as the sheet from its header on.
      const gap = rowNumber - last - 1;
      if (gap > 0) batch += "\n".repeat(gap);
    }
    last = rowNumber;
    batch += cells.map((c) => csvField(c, sep)).join(sep) + "\n";
    if (batch.length > 1 << 20) {
      chunks.push(encoder.encode(batch));
      batch = "";
    }
  }
  if (!sep) return null;
  if (batch) chunks.push(encoder.encode(batch));
  return joinBytes(chunks);
}

function cellValue(
  a: Map<string, string>,
  inner: string,
  shared: string[],
  styles: Styles,
  date1904: boolean,
): string {
  const type = a.get("t") ?? "n";
  if (type === "inlineStr") {
    const is = INLINE.exec(inner);
    return is ? itemText(is[0]) : "";
  }
  const v = unescapeXml(VALUE.exec(inner)?.[1] ?? "");
  if (!v) return "";
  switch (type) {
    case "n": {
      const text = v.trim();
      const style = Number(a.get("s") ?? 0);
      const float = /[.eE]/.test(text);
      if (!float && !/^[+-]?\d+$/.test(text)) throw new Unsupported("number " + text);
      if (styles.dates.has(style)) {
        if (styles.durations.has(style)) throw new Unsupported("duration format");
        return excelDate(Number(text), date1904);
      }
      if (!float) return BigInt(text).toString();
      const f = Number(text);
      if (Number.isNaN(f) && !/^[+-]?nan$/i.test(text)) throw new Unsupported("number " + text);
      return pyFloat(f);
    }
    case "s": {
      const s = shared[Number(v)];
      if (s === undefined) throw new Unsupported("shared string " + v);
      return s;
    }
    case "b":
      return Number(v) ? "true" : "false";
    case "d": {
      const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(v);
      if (!m) throw new Unsupported("ISO cell " + v);
      return `${m[1]}-${m[2]}-${m[3]}`;
    }
    default:
      return v;
  }
}

function joinBytes(chunks: Uint8Array[]): Uint8Array<ArrayBuffer> {
  const out = new Uint8Array(chunks.reduce((n, c) => n + c.length, 0));
  let at = 0;
  for (const c of chunks) {
    out.set(c, at);
    at += c.length;
  }
  return out;
}

export function isWorkbook(name: string): boolean {
  return /\.xls[xm]$/i.test(name);
}

/** The workbook's one sheet with data as CSV text, with the file name to send it
 *  under; null when it is not read here (see the head of this file). */
export async function workbookAsCsv(
  name: string,
  bytes: Uint8Array,
): Promise<{ filename: string; bytes: Uint8Array<ArrayBuffer> } | null> {
  if (
    !isWorkbook(name) ||
    typeof DecompressionStream === "undefined" ||
    typeof TextDecoderStream === "undefined"
  )
    return null;
  try {
    const zip = zipEntries(bytes);
    const part = (path: string) => {
      const entry = zip.get(path.toLowerCase());
      return entry ? partStream(bytes, entry) : null;
    };
    const text = async (path: string) => {
      const stream = part(path);
      return stream ? wholeText(stream) : "";
    };
    const root = relations(await text("_rels/.rels"));
    const office = [...root.values()].find((r) => r.type.endsWith("/officeDocument"));
    const workbookPath = office ? resolve("", office.target) : "xl/workbook.xml";
    const workbook = await text(workbookPath);
    if (!workbook) throw new Unsupported("no workbook");
    const rels = relations(await text(relsOf(workbookPath)));
    const byType = (suffix: string) =>
      [...rels.values()].find((r) => r.type.endsWith(suffix))?.target;
    const pr = startTags(workbook, "workbookPr")[0];
    const date1904 = ["1", "true"].includes(pr?.get("date1904") ?? "");

    const stylesTarget = byType("/styles");
    const styles = readStyles(stylesTarget ? await text(resolve(workbookPath, stylesTarget)) : "");
    const shared: string[] = [];
    const sharedTarget = byType("/sharedStrings");
    const sharedStream = sharedTarget ? part(resolve(workbookPath, sharedTarget)) : null;
    if (sharedStream)
      for await (const si of elements(sharedStream, "si"))
        shared.push(itemText(si).replace(/x005F_/g, ""));

    let found: Uint8Array<ArrayBuffer> | null = null;
    for (const sheet of startTags(workbook, "sheet")) {
      const id = [...sheet.entries()].find(([k]) => /:id$/.test(k))?.[1];
      const rel = id ? rels.get(id) : undefined;
      if (!rel || !rel.type.endsWith("/worksheet")) continue;
      const stream = part(resolve(workbookPath, rel.target));
      if (!stream) throw new Unsupported("missing sheet " + rel.target);
      const read = await readSheet(stream, shared, styles, date1904, !!found);
      if (!read) continue;
      if (found) return null; // several sheets with data: the box picks the table
      found = read;
    }
    if (!found) return null;
    return { filename: name.replace(/\.xls[xm]$/i, ".csv"), bytes: found };
  } catch {
    // Unsupported or unreadable here: the box reads the workbook itself.
    return null;
  }
}
