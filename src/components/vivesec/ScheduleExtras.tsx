/* The output of a schedule besides its rule and target (Office AI and Matrix AI):
   a folder under the target, a file name template with the run's date and case
   number, the case number of each run, and which outcomes of a run are announced
   (the task list's "new" mark and the browser notice). The box checks every field
   again (adapter/schedule_output.py) and shows the first file name by the template. */

import { useEffect, useState } from "react";
import { useLang } from "./i18n";
import { DEFAULT_EXTRAS } from "./schedule-extras";
import {
  previewOfficeSchedule,
  type OfficeScheduleRule,
  type ScheduleExtras,
  type ScheduleNotify,
} from "@/lib/api/rag.functions";

const FIELD =
  "rounded-md border border-ink/15 bg-transparent px-2 py-1 text-[12px] text-ink outline-none focus:border-ink/40";
const NOTIFY: [ScheduleNotify, string][] = [
  ["done", "complete"],
  ["partial", "partial result"],
  ["failed", "error or skipped run"],
];
const TOKENS = "{DATE} {TIME} {YYYY} {MM} {DD} {CASE} {TITLE}";

/** The first run's file name by the template, as the box makes it. */
function useNamePreview(
  source: { jobId?: string; scheduleId?: string },
  rule: OfficeScheduleRule,
  template: string,
  format: string,
  drive: string,
) {
  const [name, setName] = useState<string | null>(null);
  const key = JSON.stringify([source, rule, template, format, drive]);
  useEffect(() => {
    if (!template.trim()) {
      setName(null);
      return;
    }
    let cancelled = false;
    const timer = window.setTimeout(() => {
      previewOfficeSchedule({
        ...source,
        recurrence: rule,
        nameTemplate: template,
        format,
        drive: drive || undefined,
      })
        .then((p) => !cancelled && setName(p.namePreview))
        .catch(() => !cancelled && setName(null));
    }, 400);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
    // `key` stands for the source, the rule, the template, the format and the drive
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return name;
}

export function ScheduleExtrasFields({
  value,
  onChange,
  caseRuns,
  source,
  rule,
  format,
  drive,
  disabled,
}: {
  value: ScheduleExtras;
  onChange: (value: ScheduleExtras) => void;
  /** The case-number rules the app offers ([]: none). */
  caseRuns: ("same" | "new")[];
  source: { jobId?: string; scheduleId?: string };
  rule: OfficeScheduleRule;
  format: string;
  drive: string;
  disabled?: boolean;
}) {
  const { tm } = useLang();
  const set = (patch: ScheduleExtras) => onChange({ ...value, ...patch });
  const notify = value.notify ?? DEFAULT_EXTRAS.notify ?? [];
  const preview = useNamePreview(source, rule, value.nameTemplate ?? "", format, drive);
  return (
    <fieldset disabled={disabled} className="space-y-2 text-[12px]">
      <label className="flex flex-wrap items-center gap-2">
        <span className="w-28 shrink-0 text-ink/60">{tm("Target folder")}</span>
        <input
          value={value.folder ?? ""}
          onChange={(e) => set({ folder: e.target.value })}
          placeholder={tm("e.g. Reports/Monthly")}
          maxLength={200}
          className={`${FIELD} min-w-0 flex-1`}
        />
      </label>
      <div className="text-[11px] text-ink/50">
        {tm(
          "A folder under the target, in the box's own rooms; empty: the result folder. Its access is checked at each run.",
        )}
      </div>
      <label className="flex flex-wrap items-center gap-2">
        <span className="w-28 shrink-0 text-ink/60">{tm("File name")}</span>
        <input
          value={value.nameTemplate ?? ""}
          onChange={(e) => set({ nameTemplate: e.target.value })}
          placeholder="{CASE} {TITLE} {DATE}"
          maxLength={120}
          className={`${FIELD} min-w-0 flex-1`}
        />
      </label>
      <div className="text-[11px] text-ink/50">
        {tm("Tokens: {tokens}. Empty: the box's own name.").replace("{tokens}", TOKENS)}
        {preview && (
          <div className="text-ink/70">{tm("First file: {name}").replace("{name}", preview)}</div>
        )}
      </div>
      {caseRuns.length > 0 && (
        <label className="flex flex-wrap items-center gap-2">
          <span className="w-28 shrink-0 text-ink/60">{tm("Case number")}</span>
          <select
            value={value.caseRun ?? ""}
            onChange={(e) =>
              set({
                caseRun:
                  e.target.value === "same" || e.target.value === "new" ? e.target.value : null,
              })
            }
            className={FIELD}
          >
            <option value="">{tm("as in the task")}</option>
            {caseRuns.includes("same") && (
              <option value="same">{tm("every run on the same case number")}</option>
            )}
            {caseRuns.includes("new") && (
              <option value="new">{tm("a new case number for each run")}</option>
            )}
          </select>
        </label>
      )}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="w-28 shrink-0 text-ink/60">{tm("Notify me")}</span>
        {NOTIFY.map(([kind, label]) => (
          <label key={kind} className="inline-flex items-center gap-1">
            <input
              type="checkbox"
              checked={notify.includes(kind)}
              onChange={(e) =>
                set({
                  notify: e.target.checked
                    ? NOTIFY.map(([k]) => k).filter((k) => k === kind || notify.includes(k))
                    : notify.filter((k) => k !== kind),
                })
              }
            />
            {tm(label)}
          </label>
        ))}
      </div>
    </fieldset>
  );
}
