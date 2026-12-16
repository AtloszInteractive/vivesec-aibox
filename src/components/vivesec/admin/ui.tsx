// Shared pieces of the administration page (E27 S7): buttons, fields, dialogs
// and the texts of the error codes. Every visible string goes through tm().

import { useEffect, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Loader2, X } from "lucide-react";

import { AdminError } from "@/lib/auth/admin-client";
import { CHANNEL_LOST_TEXT } from "@/lib/rag/frame-channel";
import { FRAME_REFUSED_TEXT } from "@/lib/rag/frame-rejection";
import { ACCENT, ACCENT_TEXT, ON_ACCENT } from "../brand";
import type { Lang } from "../i18n";
import { formatDateTime } from "../date-format";

export type Tm = (text: string) => string;

export function formatTime(seconds: number | null | undefined, lang: Lang): string {
  if (!seconds) return "—";
  return formatDateTime(seconds * 1000, lang);
}

/** `{n}`-style placeholders filled in after the translation. */
export function fill(text: string, values: Record<string, string | number>): string {
  return text.replace(/\{(\w+)\}/g, (all, key: string) =>
    key in values ? String(values[key]) : all,
  );
}

/** Comma- or line-separated list typed by the administrator. */
export function splitList(raw: string): string[] {
  const out: string[] = [];
  for (const item of raw.split(/[,\n]/)) {
    const value = item.trim();
    if (value && !out.includes(value)) out.push(value);
  }
  return out;
}

/** The last segment of a drive path, without the trailing slash. */
export function roomName(path: string): string {
  const clean = path.replace(/\/+$/, "");
  return clean.slice(clean.lastIndexOf("/") + 1) || clean;
}

export const withSlash = (path: string) => `${path.replace(/\/+$/, "")}/`;

const LEVEL_TEXT: Record<string, string> = {
  public: "Public",
  internal: "Internal",
  confidential: "Confidential",
  strictly_confidential: "Strictly confidential",
  personal: "Personal data",
};

/** The display name of a classification level (adapter/acl.py LEVELS). */
export function levelLabel(level: string | null | undefined, tm: Tm): string {
  if (!level) return "—";
  return LEVEL_TEXT[level] ? tm(LEVEL_TEXT[level]) : level;
}

// Error codes of the authentication service, the adapter and the gate, mapped
// to the English source text of the i18n table.
/** A change of the account itself needs an administrator of each of its apps
 *  (auth_service account_level). */
export const ACCOUNT_LEVEL_TEXT =
  "This account also belongs to another app of this AI Box. Its name, groups, status, password and two-factor authentication can be changed only by an administrator of each of its apps.";
// The auth service's own English explanation of these is not shown next to the text.
const NO_DETAIL = new Set(["account_level"]);
const ERROR_TEXT: Record<string, string> = {
  network: "The AI Box could not be reached.",
  refused: FRAME_REFUSED_TEXT,
  account_level: ACCOUNT_LEVEL_TEXT,
  channel_lost: CHANNEL_LOST_TEXT,
  no_answer:
    "The AI Box did not answer this request through the ViVeSecBox; the connection itself works. Try again. If it happens again, the AI Box's log has the details.",
  auth_unavailable: "The sign-in service is not available. Try again in a minute.",
  csrf: "The page has expired. Reload it and try again.",
  forbidden: "This needs the administrator role.",
  invalid_workcalendar:
    "The days were not saved: a date is not a date of its year, or it is both a rest day and a working day.",
  workcalendar_not_configured: "The work calendar is not set up on this box.",
  workcalendar_unwritable: "The work calendar could not be saved. Try again.",
  invalid_vat_rates: "The VAT rate table was not saved: an entry is not valid.",
  login_required: "Your session has ended. Sign in again.",
  user_exists: "A user with this name already exists.",
  user_not_found: "The user no longer exists. Reload the list.",
  invalid_username:
    "The username may contain lower-case letters, digits and . _ @ - (at most 64 characters).",
  invalid_roles: "A role may contain lower-case letters, digits and _ . - only.",
  invalid_groups: "A group name may contain letters, digits, space and _ . @ - only.",
  invalid_drives: "A room path is not valid.",
  invalid_display_name: "The display name is too long or contains control characters.",
  last_admin: "The last active administrator cannot be removed, suspended or demoted.",
  managed_by_directory: "This is managed in Active Directory and cannot be changed here.",
  password_too_short: "The new password is too short.",
  password_too_long: "The new password is too long.",
  password_invalid_characters: "The new password contains characters that are not allowed.",
  password_same_as_username: "The new password must differ from the username.",
  password_too_simple: "The new password is too simple: use more different characters.",
  invalid_group_map: "The group mapping is not valid.",
  map_changed: "Someone else changed the group mapping meanwhile. Reload it and try again.",
  directory_off: "Active Directory is not configured on this AI Box.",
  directory_invalid: "The Active Directory settings are not usable.",
  invalid_rules: "The permission rules are not valid.",
  rules_changed: "Someone else changed the permission rules meanwhile. Reload them and try again.",
  rules_not_configured:
    "No permission rules file is configured on this AI Box (ADAPTER_ACL_RULES).",
  rules_unreadable: "The permission rules file cannot be read.",
  rules_unwritable: "The permission rules file cannot be written.",
  exists: "A room with this name already exists.",
  invalid_path: "This name is not allowed (no leading dot, no control characters).",
  not_a_room: "This is not a room.",
  not_empty: "The room still holds files. Delete them in Documents first.",
  busy: "Uploads into this room are still in progress. Try again when they are finished.",
  "not-found": "Not found. It may have been deleted meanwhile.",
  store_disabled: "The file store is not available on this AI Box.",
  store_unavailable: "The file store is not available on this AI Box.",
  "storage locked": "The storage of the AI Box is locked.",
  templates_not_configured:
    "No template folder is configured on this AI Box (ADAPTER_TEMPLATES_DIR).",
  templates_unwritable: "The templates cannot be saved on the AI Box.",
  too_large: "The file is too large.",
  not_docx: "This is not a Word document or template (.docx, .dotx).",
  not_xlsx: "This is not an Excel workbook (.xlsx).",
  macros: "The file contains macros. Save it as a .docx or .dotx without macros.",
  linked_content:
    "The file refers to content outside itself (a linked picture, a file or network path). Embed the pictures and remove such links.",
  unsupported_content:
    "The header, footer or styles contain something the AI Box does not take over (an embedded object, a chart, a DTD).",
  unsafe_field:
    "A header or footer contains a field that can fetch content. Only page numbers, dates and document properties are allowed.",
  picture_type:
    "A picture is not PNG, JPEG, GIF, BMP, TIFF, EMF, WMF or SVG, or not what its name says.",
  unsupported_layout: "The file is built in an unusual way. Open it in Word and save it again.",
  broken: "The file is damaged or incomplete.",
  no_header: "No header row was found on the first sheet.",
  too_many_columns: "The header row has too many columns.",
  infected: "The virus scanner found malware in the file. It was not kept.",
  scanner_unavailable:
    "The virus scanner is not available, so the file cannot be checked. Try again later.",
  scan_error: "The virus scanner could not check the file.",
  invalid_layout: "The column layout is not valid.",
  profile_changed:
    "Someone else changed the company profile meanwhile. It was reloaded; try again.",
  invalid_profile: "The fact is not valid.",
  invalid_documents: "The document selection is not valid.",
  length_required: "The upload did not arrive completely. Try again.",
  incomplete: "The upload did not arrive completely. Try again.",
  not_ready: "This version is no longer ready to install. Refresh the page.",
  request_pending: "A request is already waiting for the updater.",
  nothing_to_roll_back: "There is no earlier version to go back to.",
  no_data_copy: "The last update took no data copy.",
  already_previous: "The previous version runs already.",
  updates_unavailable: "Updates are not set up on this AI Box.",
  checked_recently: "The AI Box checked for updates a moment ago. Try again in a minute.",
  check_unavailable: "No update check can run now.",
  defs_unavailable: "Virus definitions cannot be updated from here on this AI Box.",
  timezone_unavailable: "The time zone cannot be set from here on this AI Box.",
  unknown_zone: "The AI Box does not know this time zone.",
  running: "The AI Box is still working on the previous request.",
  online_off: "Downloading definitions is switched off on this AI Box (MATRIX_CLAMAV_ONLINE).",
  downloaded_recently: "The definitions were downloaded less than an hour ago. Try again later.",
  no_upload: "There is no uploaded file to install.",
  unknown_file: "Only main.cvd, daily.cvd and bytecode.cvd can be uploaded.",
  invalid_chunk: "The upload did not arrive completely. Try again.",
  offset_mismatch: "The upload was interrupted. Remove the files and upload them again.",
  not_cvd: "The file is not a ClamAV database (.cvd).",
  box_shutting_down:
    "The AI Box is shutting down and takes no new tasks. Try again after it is back.",
  power_unavailable: "This AI Box cannot be shut down from the administration page.",
  host_unavailable:
    "The status service of the AI Box does not answer, so it cannot be shut down from here.",
  power_off: "Shutting down from the administration page is switched off on this AI Box.",
  already_shutting_down: "The AI Box is already shutting down.",
  update_running: "An update is running. Wait until it has finished.",
  not_draining: "The shutdown is no longer waiting for the tasks. Refresh the page.",
  library_not_configured:
    "No template folder is configured on this AI Box (ADAPTER_TEMPLATES_DIR).",
  library_full: "The template library is full. Delete a template first.",
  name_exists: "A template with this name already exists.",
  assignment_off: "This AI Box has no room assignment: every template is available to every user.",
  library_unreadable: "The template library cannot be read.",
  not_found: "The template no longer exists. Refresh the list.",
  invalid_name: "This name is not allowed (empty, too long or with control characters).",
  invalid_rooms: "A room is not valid. Choose the rooms from the list.",
  invalid_content: "The file is empty or did not arrive correctly.",
  invalid_id: "The template is not valid. Refresh the list.",
  invalid_json: "The request could not be read. Try again.",
  not_presentation: "Only a presentation (.pptx, .potx) can be the default slide master.",
  not_pptx: "This is not a PowerPoint presentation or template (.pptx, .potx).",
  not_ooxml: "This is not a Word, Excel or PowerPoint file.",
  embedded_object:
    "The file contains an embedded object (an embedded file, a chart with its own workbook). Remove it.",
  external_data:
    "The file takes data from outside itself (an external workbook, a data connection or a mail merge source). Remove such links.",
  unsafe_formula:
    "A formula can reach outside the file or run code (for example WEBSERVICE or DDE). Remove it.",
  pivot: "The file contains a pivot table, which is not supported yet.",
  revisions: "The file has tracked changes. Accept or reject them and save it again.",
  comments: "The file has comments. Delete them and save it again.",
  not_image: "This is not a PNG or JPEG picture.",
  too_small: "The picture is too small for a logo.",
  too_many_pixels: "The picture has too many pixels. Make it smaller (at most 1000 × 1000).",
  unsupported_image:
    "This kind of picture is not supported. Save it as an 8-bit PNG (not interlaced) or an RGB JPEG.",
};

// The template library takes Word, Excel and PowerPoint files whole, so a few
// codes read differently than for the Word frame above.
const LIBRARY_ERROR_TEXT: Record<string, string> = {
  macros: "The file contains macros. Save it in a format without macros.",
  unsupported_content:
    "The file contains something the AI Box does not take over (an unknown part or a DTD).",
  unsafe_field:
    "A Word field can fetch content or run something (for example INCLUDETEXT or DDE). Only simple fields such as page numbers and dates are allowed.",
};

export function errorText(error: unknown, tm: Tm, library = false): string {
  if (error instanceof AdminError) {
    const known = (library && LIBRARY_ERROR_TEXT[error.code]) || ERROR_TEXT[error.code];
    const text = known ? tm(known) : `${tm("The request failed.")} (${error.code})`;
    return error.detail && !NO_DETAIL.has(error.code) ? `${text} ${error.detail}` : text;
  }
  return tm("The request failed.");
}

/* ------------------------------------------------------------------ controls */

type ButtonKind = "primary" | "secondary" | "danger";

export function Button({
  kind = "secondary",
  busy = false,
  disabled = false,
  onClick,
  type = "button",
  title,
  children,
}: {
  kind?: ButtonKind;
  busy?: boolean;
  disabled?: boolean;
  onClick?: () => void;
  type?: "button" | "submit";
  title?: string;
  children: ReactNode;
}) {
  const base =
    "inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition disabled:opacity-50";
  const styles: Record<ButtonKind, string> = {
    primary: "hover:brightness-110",
    secondary: "border border-ink/15 bg-ink/5 text-ink/85 hover:bg-ink/10",
    danger:
      "border border-rose-400/40 bg-rose-500/10 text-rose-800 dark:text-rose-100 hover:bg-rose-500/20",
  };
  return (
    <button
      type={type}
      title={title}
      onClick={onClick}
      disabled={busy || disabled}
      className={`${base} ${styles[kind]}`}
      style={kind === "primary" ? { backgroundColor: ACCENT, color: ON_ACCENT } : undefined}
    >
      {busy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
      {children}
    </button>
  );
}

export function TextField({
  label,
  hint,
  error,
  ...input
}: {
  label: string;
  hint?: string;
  /** A problem with this field's value, shown under it. */
  error?: string;
} & React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label className="block">
      <span className="mb-1 block text-[11px] font-medium text-ink/65">{label}</span>
      <input
        {...input}
        aria-invalid={error ? true : undefined}
        className={`w-full rounded-lg border bg-ink/5 px-2.5 py-1.5 text-sm text-ink outline-none transition placeholder:text-ink/30 focus:border-brand-soft focus:ring-2 focus:ring-[#8C49E9]/40 disabled:opacity-60 ${error ? "border-rose-400/60" : "border-ink/15"}`}
      />
      {error ? (
        <span role="alert" className="mt-1 block text-[11px] text-rose-700 dark:text-rose-300">
          {error}
        </span>
      ) : (
        hint && <span className="mt-1 block text-[11px] text-ink/45">{hint}</span>
      )}
    </label>
  );
}

export function SelectField({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: { value: string; label: string }[];
  onChange: (value: string) => void;
}) {
  return (
    <label className="block">
      <span className="mb-1 block text-[11px] font-medium text-ink/65">{label}</span>
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="w-full rounded-lg border border-ink/15 bg-surface-1 px-2.5 py-1.5 text-sm text-ink outline-none focus:border-brand-soft"
      >
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </label>
  );
}

export function Checkbox({
  label,
  checked,
  onChange,
  disabled,
}: {
  label: ReactNode;
  checked: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
}) {
  return (
    <label className="flex cursor-pointer items-center gap-2 text-xs text-ink/80">
      <input
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
        className="h-3.5 w-3.5 accent-[#8C49E9]"
      />
      <span>{label}</span>
    </label>
  );
}

export function Badge({
  tone = "neutral",
  children,
}: {
  tone?: "neutral" | "accent" | "ok" | "warn" | "bad";
  children: ReactNode;
}) {
  const tones = {
    neutral: "border-ink/15 bg-ink/5 text-ink/70",
    accent: "border-[#8C49E9]/50 bg-[#8C49E9]/15 text-brand-soft dark:text-[#D9C5FA]",
    ok: "border-emerald-400/40 bg-emerald-500/10 text-emerald-800 dark:text-emerald-100",
    warn: "border-amber-400/40 bg-amber-500/10 text-amber-800 dark:text-amber-100",
    bad: "border-rose-400/40 bg-rose-500/10 text-rose-800 dark:text-rose-100",
  };
  return (
    <span
      className={`inline-flex items-center whitespace-nowrap rounded-full border px-2 py-0.5 text-[10.5px] ${tones[tone]}`}
    >
      {children}
    </span>
  );
}

export function Card({
  title,
  icon,
  actions,
  children,
}: {
  title?: ReactNode;
  icon?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="rounded-2xl border border-ink/10 bg-surface-3 p-4 shadow-xl shadow-shade/30">
      {(title || actions) && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h2 className="flex items-center gap-2 text-sm font-semibold text-ink">
            {icon && <span style={{ color: ACCENT_TEXT }}>{icon}</span>}
            {title}
          </h2>
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </div>
      )}
      {children}
    </section>
  );
}

export function Notice({ tone, children }: { tone: "error" | "warn" | "ok"; children: ReactNode }) {
  const tones = {
    error: "border-rose-400/40 bg-rose-500/10 text-rose-800 dark:text-rose-100",
    warn: "border-amber-400/40 bg-amber-500/10 text-amber-800 dark:text-amber-100",
    ok: "border-emerald-400/40 bg-emerald-500/10 text-emerald-800 dark:text-emerald-100",
  };
  return (
    <p
      role={tone === "error" ? "alert" : "status"}
      className={`rounded-lg border px-3 py-2 text-xs ${tones[tone]}`}
    >
      {children}
    </p>
  );
}

export function Dialog({
  title,
  onClose,
  children,
  footer,
  wide = false,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
  footer: ReactNode;
  wide?: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const footerRef = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const focusable = () =>
      Array.from(
        ref.current?.querySelectorAll<HTMLElement>(
          "input, select, textarea, button, [href], [tabindex]:not([tabindex='-1'])",
        ) ?? [],
      ).filter((el) => !(el as HTMLButtonElement).disabled && el.tabIndex >= 0);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") close.current();
      if (e.key !== "Tab") return;
      // Modal: Tab cycles inside the dialog, never out to the page behind it.
      const items = focusable();
      if (items.length === 0) return;
      const first = items[0];
      const last = items[items.length - 1];
      const active = document.activeElement as HTMLElement | null;
      if (!active || !ref.current?.contains(active)) {
        e.preventDefault();
        (e.shiftKey ? last : first).focus();
      } else if (e.shiftKey && active === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && active === last) {
        e.preventDefault();
        first.focus();
      }
    };
    const opener = document.activeElement as HTMLElement | null;
    document.addEventListener("keydown", onKey);
    // A field first; otherwise the confirming button (the last one in the footer).
    const field = ref.current?.querySelector<HTMLElement>("input, select, textarea");
    const buttons = Array.from(
      footerRef.current?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ?? [],
    );
    (field ?? buttons[buttons.length - 1] ?? focusable()[0])?.focus();
    return () => {
      document.removeEventListener("keydown", onKey);
      if (opener && opener.isConnected) opener.focus();
    };
  }, []);
  // On document.body: inside a panel (the task list) the panel's stacking context
  // would let the drive side panel paint over the dialog. Above every overlay that
  // is itself portalled to the body (the embedded administration is z-[100], the
  // link dialog z-[120]), or the dialog opens unseen behind it.
  return createPortal(
    <div
      className="fixed inset-0 z-[130] flex items-center justify-center bg-black/60 px-4 py-6"
      role="presentation"
    >
      <div
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={`flex max-h-full w-full ${wide ? "max-w-2xl" : "max-w-md"} flex-col rounded-2xl border border-ink/10 bg-surface-3 shadow-2xl shadow-shade/60`}
      >
        <div className="flex items-center justify-between border-b border-ink/10 px-4 py-3">
          <h3 className="text-sm font-semibold text-ink">{title}</h3>
          <button
            type="button"
            onClick={onClose}
            className="rounded-md p-1 text-ink/60 hover:bg-ink/10 hover:text-ink"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="flex-1 space-y-3 overflow-y-auto px-4 py-4">{children}</div>
        <div ref={footerRef} className="flex justify-end gap-2 border-t border-ink/10 px-4 py-3">
          {footer}
        </div>
      </div>
    </div>,
    document.body,
  );
}

/** A random password that passes the box's policy (16 characters, mixed). */
export function generatePassword(): string {
  const alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789-_.";
  const limit = 256 - (256 % alphabet.length);
  const out: string[] = [];
  while (out.length < 16) {
    const bytes = new Uint8Array(32);
    crypto.getRandomValues(bytes);
    for (const b of bytes) {
      if (b < limit && out.length < 16) out.push(alphabet[b % alphabet.length]);
    }
  }
  return out.join("");
}
