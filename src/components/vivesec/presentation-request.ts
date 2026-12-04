/** E32 S3: does the Office chat message ask the box to MAKE a presentation?
 *  A maker verb followed by a presentation noun in the same sentence (EN, HU, DE, DA).
 *  Mentioning a presentation ("what does the presentation say", a file name, a quoted
 *  title) or the Hungarian "diák" (students) alone is not a request: in doubt the
 *  normal chat answer is the safe outcome (it has the PPTX save button too). */

const WORD = String.raw`[\p{L}\p{N}'’-]+`;
const START = String.raw`(?<![\p{L}\p{N}])`;
const END = String.raw`(?![\p{L}\p{N}])`;

const VERBS = [
  // HU
  String.raw`készít\p{L}*`,
  String.raw`csinál\p{L}*`,
  String.raw`összeállít\p{L}*`,
  String.raw`állíts(?:d)?\s+össze`,
  String.raw`írj`,
  String.raw`írd`,
  String.raw`kérek`,
  String.raw`kérnék`,
  String.raw`szeretnék`,
  String.raw`generál\p{L}*`,
  String.raw`h[oa]zz?(?:d)?\s+létre`,
  // EN
  String.raw`make`,
  String.raw`create`,
  String.raw`prepare`,
  String.raw`build`,
  String.raw`draft`,
  String.raw`generate`,
  String.raw`produce`,
  String.raw`write`,
  String.raw`put\s+together`,
  String.raw`need`,
  String.raw`want`,
  // DE
  String.raw`erstell\p{L}*`,
  String.raw`mach\p{L}*`,
  String.raw`bereit\p{L}*`,
  String.raw`schreib\p{L}*`,
  String.raw`generier\p{L}*`,
  String.raw`entwirf\p{L}*`,
  String.raw`brauche`,
  // DA
  String.raw`lav\p{L}*`,
  String.raw`opret\p{L}*`,
  String.raw`forbered\p{L}*`,
  String.raw`skriv\p{L}*`,
  String.raw`udarbejd\p{L}*`,
  String.raw`generer\p{L}*`,
];

// Bare nouns (or the plain accusative / plural): "prezentációban", "presentation's" and the
// like are about a presentation, not a request for one.
const NOUNS = [
  String.raw`prezent[aá]ci(?:ó|o)(?:t|k|kat)?`,
  String.raw`diasor(?:t|ok|okat)?`,
  String.raw`di[aá]t`,
  String.raw`di[aá]kat`,
  String.raw`presentations?`,
  String.raw`slides?`,
  String.raw`slide\s*decks?`,
  String.raw`decks?`,
  String.raw`powerpoint`,
  String.raw`präsentation(?:en)?`,
  String.raw`folien`,
  String.raw`præsentation(?:er|en)?`,
  String.raw`dias`,
];

const REQUEST = new RegExp(
  `${START}(?:${VERBS.join("|")})(?:\\s+${WORD}){0,6}?\\s+(?:${NOUNS.join("|")})${END}`,
  "iu",
);

// A file name or a quoted title is not the thing asked for.
const FILE_NAME = /\S+\.(?:pptx?|potx|docx?|xlsx?|pdf|csv|txt|md)(?![\p{L}\p{N}])/giu;
const QUOTED = /"[^"]*"|„[^”"]*[”"]|“[^”]*”|«[^»]*»|'[^']{2,}'/gu;

export function asksForPresentation(message: string): boolean {
  const text = message.replace(QUOTED, " ").replace(FILE_NAME, " ");
  return REQUEST.test(text);
}
