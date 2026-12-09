/* Which drive a file comes from (R-K5): sources, the file panel, a proposal's
   files and a task's items name their drive once the search scope spans more
   than one drive, or when a file is not on the active drive. */
import { createContext, useContext } from "react";
import { EyeOff } from "lucide-react";
import type { ScopeDrive } from "@/lib/api/rag.functions";
import { useLang } from "./i18n";

export type DriveScopeValue = {
  /** The drives of the scope as /ui/scope reports them (with display names). */
  drives: ScopeDrive[];
  /** The active drive's root. */
  active: string;
  /** The current search scope covers more than one drive. */
  multi: boolean;
};

const DriveScopeContext = createContext<DriveScopeValue>({ drives: [], active: "", multi: false });

export const DriveScopeProvider = DriveScopeContext.Provider;

const trim = (path: string) => path.replace(/\/+$/, "");

/** The drive root of a box path: one of the scope's drives, else the first
 *  folder under a prefix (`/storage/drives/<name>`, `/storage/local/<name>`). */
function rootOf(path: string, drives: ScopeDrive[]): string {
  const clean = trim(path);
  const known = drives.find((d) => clean === trim(d.path) || clean.startsWith(`${trim(d.path)}/`));
  if (known) return trim(known.path);
  const parts = clean.split("/").filter(Boolean);
  return parts.length >= 3 && parts[0] === "storage" ? `/${parts.slice(0, 3).join("/")}` : "";
}

/** The display name of the drive a path is on, when it should be shown:
 *  the scope spans several drives, or the path is not on the active one. */
function driveLabel(path: string, scope: DriveScopeValue): string {
  const root = rootOf(path, scope.drives);
  if (!root) return "";
  if (!scope.multi && (!scope.active || root === trim(scope.active))) return "";
  const known = scope.drives.find((d) => trim(d.path) === root);
  return known?.name || root.split("/").pop() || "";
}

export function useDriveLabel(): (path: string) => string {
  const scope = useContext(DriveScopeContext);
  return (path: string) => driveLabel(path, scope);
}

const fold = (text: string) => text.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase();

/** AC9: is a folder or file left out of the search by its name or a folder's
 *  name below the drive root (adapter/source_exclude.py)? `markers` come
 *  folded from /ui/scope; the box decides, this only marks it on screen. */
export function isExcludedPath(path: string, markers: string[], drives: ScopeDrive[]): boolean {
  if (!markers.length || !path) return false;
  const clean = trim(path);
  const root = rootOf(clean, drives);
  const rest = root && clean.startsWith(`${root}/`) ? clean.slice(root.length + 1) : clean;
  return rest
    .split("/")
    .filter(Boolean)
    .some((part) => {
      const name = fold(part);
      return markers.some((marker) => name.startsWith(marker));
    });
}

/** A small badge with the drive's name; nothing when it need not be shown. */
export function DriveTag({ path, className = "" }: { path: string; className?: string }) {
  const label = useDriveLabel()(path);
  if (!label) return null;
  return (
    <span
      title={label}
      className={`shrink-0 truncate rounded-full border border-ink/10 bg-shade/30 px-1.5 py-0.5 text-[10px] text-ink/60 ${className}`}
      style={{ maxWidth: "10rem" }}
    >
      {label}
    </span>
  );
}

/** AC9: says that the search leaves this folder or file out (by its name). */
export function ExcludedTag({ className = "" }: { className?: string }) {
  const { tm } = useLang();
  return (
    <span
      title={tm(EXCLUDED_HINT)}
      className={`inline-flex shrink-0 items-center gap-1 rounded-full border border-ink/10 bg-shade/30 px-1.5 py-0.5 text-[10px] text-ink/60 ${className}`}
    >
      <EyeOff className="h-2.5 w-2.5" />
      {tm("Not searched")}
    </span>
  );
}

const EXCLUDED_HINT =
  "Left out of search because of its name or its folder's name. Select it to use it anyway.";
