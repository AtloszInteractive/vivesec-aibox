/* The default and the saved extras of a schedule (ScheduleExtras.tsx shows them). */

import type { OfficeSchedule, ScheduleExtras } from "@/lib/api/rag.functions";

export const DEFAULT_EXTRAS: ScheduleExtras = {
  folder: "",
  nameTemplate: "",
  notify: ["done", "partial", "failed"],
  caseRun: null,
};

/** The extras of a saved schedule, for its editor. */
export function extrasOf(schedule: OfficeSchedule): ScheduleExtras {
  return {
    folder: schedule.folder,
    nameTemplate: schedule.nameTemplate,
    notify: schedule.notify,
    caseRun: schedule.caseRun,
  };
}
