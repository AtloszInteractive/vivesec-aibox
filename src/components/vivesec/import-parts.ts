// A large structured export travels in parts. The ViVeSecBox tile's frame socket
// does not carry a request of several megabytes (measured: a 6.6 MB contact list
// never reached the AI Box), so the column check gets the head of the file and the
// import gets it in parts of whole records, the header repeated in each.
// Byte-level: UTF-8 and the single-byte code pages split alike; UTF-16 stays whole.

const DELIMITED = new Set([".csv", ".tsv", ".txt"]);
const LINES = new Set([".jsonl", ".ndjson"]);

/** Bytes of one part (about 680 KB in base64 on the wire): close to the exports of a
 *  few hundred KB known to pass the tile, the limit between them and 6.6 MB unknown. */
export const IMPORT_PART_BYTES = 512 * 1024;
/** Bytes of the head sent for the column check and for learning a source. */
export const IMPORT_HEAD_BYTES = 256 * 1024;

function extension(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot >= 0 ? name.slice(dot).toLowerCase() : "";
}

function utf16(bytes: Uint8Array): boolean {
  return (
    bytes.length >= 2 &&
    ((bytes[0] === 0xff && bytes[1] === 0xfe) || (bytes[0] === 0xfe && bytes[1] === 0xff))
  );
}

/** Whether the file can be cut into records here (delimited text, one JSON per line). */
export function splittable(name: string, bytes: Uint8Array): boolean {
  const ext = extension(name);
  return (DELIMITED.has(ext) || LINES.has(ext)) && !utf16(bytes);
}

/** The end offsets (exclusive) of the file's records. A delimited file's newline
 *  inside double quotes belongs to the field; a JSON line never holds a raw one. */
function recordEnds(bytes: Uint8Array, quoted: boolean): number[] {
  const ends: number[] = [];
  let inQuotes = false;
  for (let i = 0; i < bytes.length; i++) {
    const b = bytes[i];
    if (quoted && b === 0x22) inQuotes = !inQuotes;
    else if (b === 0x0a && !inQuotes) ends.push(i + 1);
  }
  if (!ends.length || ends[ends.length - 1] < bytes.length) ends.push(bytes.length);
  return ends;
}

function joined(head: Uint8Array, body: Uint8Array): Uint8Array {
  const out = new Uint8Array(head.length + body.length);
  out.set(head, 0);
  out.set(body, head.length);
  return out;
}

/** The parts of a file, each at most about `maxBytes` (a single longer record is a
 *  part of its own); the delimited header starts every part. One part when the
 *  file fits or cannot be split. `records`: the records before the part, so a
 *  problem row of a part can be named as the row of the whole file. */
export function importParts(
  name: string,
  bytes: Uint8Array,
  maxBytes = IMPORT_PART_BYTES,
): { bytes: Uint8Array; records: number }[] {
  if (bytes.length <= maxBytes || !splittable(name, bytes)) return [{ bytes, records: 0 }];
  const delimited = DELIMITED.has(extension(name));
  const ends = recordEnds(bytes, delimited);
  const headerEnd = delimited ? ends[0] : 0;
  const header = bytes.subarray(0, headerEnd);
  const bodyEnds = delimited ? ends.slice(1) : ends;
  const parts: { bytes: Uint8Array; records: number }[] = [];
  let start = headerEnd;
  let records = 0;
  let count = 0;
  for (let i = 0; i < bodyEnds.length; i++) {
    const end = bodyEnds[i];
    count++;
    const next = bodyEnds[i + 1];
    const last = next === undefined;
    if (last || header.length + (next - start) > maxBytes) {
      parts.push({ bytes: joined(header, bytes.subarray(start, end)), records });
      records += count;
      count = 0;
      start = end;
    }
  }
  return parts.length ? parts : [{ bytes, records: 0 }];
}

/** The head of a splittable file, whole records only (the header and at least
 *  one record); the file itself when it is small or cannot be split. */
export function importHead(name: string, bytes: Uint8Array, maxBytes = IMPORT_HEAD_BYTES) {
  if (bytes.length <= maxBytes || !splittable(name, bytes)) return bytes;
  const ends = recordEnds(bytes, DELIMITED.has(extension(name)));
  let cut = ends[Math.min(1, ends.length - 1)];
  for (const end of ends) {
    if (end > maxBytes) break;
    cut = end;
  }
  return bytes.subarray(0, cut);
}
