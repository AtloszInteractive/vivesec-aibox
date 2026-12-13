/**
 * The language the UI shows now, for text raised outside a component (an
 * Error thrown by the frame socket layer). LanguageProvider keeps it current.
 */
import { translateExact } from "./i18n-data";

let active: "EN" | "HU" | "DA" | "DE" = "EN";

export function setActiveLang(lang: typeof active): void {
  active = lang;
}

/** An English source text in the shown language (the text itself when it has no translation). */
export function translateActive(text: string): string {
  if (active === "EN") return text;
  return translateExact(text, active) ?? text;
}
