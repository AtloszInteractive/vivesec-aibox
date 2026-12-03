/* Which drive a file comes from (R-K5): sources, the file panel, a proposal's
   files and a task's items name their drive once the search scope spans more
   than one drive, or when a file is not on the active drive. */
import { createContext, useContext } from "react";
import type { ScopeDrive } from "@/lib/api/rag.functions";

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
