/* The Matrix AI's "Schedule…" on a finished task of the task list: the same dialog
   as the Office AI's (OfficeSchedule.tsx), on the job the list shows. The box
   decides what can be scheduled (a finished background task), checks the account's
   access at every run and saves the answer into a room. */

import { ScheduleButton } from "./OfficeSchedule";
import type { BackgroundJob, OfficeTaskView } from "@/lib/api/rag.functions";

export function MatrixScheduleButton({ job, drive }: { job: BackgroundJob; drive: string }) {
  if (job.status !== "done" || job.kind || job.schedule_id) return null;
  // The dialog reads only these fields of a task's view: a Matrix task has no
  // sample, no saves and no refinements.
  const view = {
    jobId: job.job_id,
    query: job.title || job.query || "",
    rootQuery: null,
    refines: null,
    outputs: [],
    template: null,
    saves: [],
    started: job.started ?? null,
    finished: job.finished ?? null,
  } as unknown as OfficeTaskView;
  return <ScheduleButton view={view} drive={drive} />;
}
