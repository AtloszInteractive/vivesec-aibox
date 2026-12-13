// Every schedule of this app (the administrator's view): owner, rule, next run,
// state and last outcome; an administrator pauses or resumes any of them. The
// adapter audits both (the file store's event log and the query log), and an
// administrator's pause holds against the owner until an administrator resumes it.

import { useCallback, useEffect, useState } from "react";
import { CalendarClock, Pause, Play, RefreshCw } from "lucide-react";

import {
  listAdminSchedules,
  setAdminScheduleState,
  type AdminSchedule,
  type AdminSchedules,
} from "@/lib/auth/admin-client";
import type { OfficeScheduleRule } from "@/lib/api/rag.functions";
import { useLang } from "../i18n";
import { boxTimeText, ruleText, scheduleOutcomeText, skipReasonText } from "../schedule-text";
import { Badge, Button, Card, Notice, errorText, roomName } from "./ui";

function stateBadge(schedule: AdminSchedule, tm: (text: string) => string) {
  switch (schedule.state) {
    case "active":
      return <Badge tone="ok">{tm("Active")}</Badge>;
    case "paused":
      return <Badge tone="warn">{tm("Paused")}</Badge>;
    case "ended":
      return <Badge>{tm("Ended")}</Badge>;
    default:
      return <Badge>{tm("Waiting for approval")}</Badge>;
  }
}

export function SchedulesTab() {
  const { tm, lang } = useLang();
  const [data, setData] = useState<AdminSchedules | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");

  const load = useCallback(async () => {
    try {
      setData(await listAdminSchedules());
      setError("");
    } catch (err) {
      setError(errorText(err, tm));
    }
  }, [tm]);

  useEffect(() => {
    void load();
  }, [load]);

  async function toggle(schedule: AdminSchedule) {
    setBusy(schedule.schedule_id);
    try {
      await setAdminScheduleState(schedule.schedule_id, schedule.state === "active");
      await load();
    } catch (err) {
      setError(errorText(err, tm));
    } finally {
      setBusy("");
    }
  }

  const schedules = data?.schedules ?? [];
  return (
    <Card
      title={tm("Schedules")}
      icon={<CalendarClock className="h-4 w-4" />}
      actions={
        <Button onClick={() => void load()}>
          <RefreshCw className="h-3.5 w-3.5" />
          {tm("Refresh")}
        </Button>
      }
    >
      <div className="space-y-3 text-xs">
        <p className="text-ink/60">
          {tm(
            "Every scheduled task of this app. A schedule you pause here stays paused until an administrator resumes it; each run checks its owner's access again.",
          )}
        </p>
        {data && (
          <p className="text-ink/50">
            {tm("Times of the box ({zone}).").replace("{zone}", data.timezone)}
          </p>
        )}
        {error && <Notice tone="error">{error}</Notice>}
        {data && schedules.length === 0 && <p className="text-ink/50">{tm("No schedules yet.")}</p>}
        {schedules.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left">
              <thead className="text-ink/50">
                <tr>
                  <th className="py-1.5 pr-3 font-medium">{tm("Task")}</th>
                  <th className="py-1.5 pr-3 font-medium">{tm("Schedule owner")}</th>
                  <th className="py-1.5 pr-3 font-medium">{tm("Next run")}</th>
                  <th className="py-1.5 pr-3 font-medium">{tm("State")}</th>
                  <th className="py-1.5 pr-3 font-medium">{tm("Last result")}</th>
                  <th className="py-1.5" />
                </tr>
              </thead>
              <tbody>
                {schedules.map((s) => {
                  const last = s.last?.outcome
                    ? scheduleOutcomeText({ outcome: s.last.outcome, reason: s.last.reason }, tm)
                    : null;
                  return (
                    <tr key={s.schedule_id} className="border-t border-ink/10 align-top">
                      <td className="py-2 pr-3">
                        <div className="max-w-[260px] truncate text-ink/85" title={s.title ?? ""}>
                          {s.title || "—"}
                        </div>
                        <div className="text-ink/50">
                          {s.recurrence
                            ? ruleText(
                                s.recurrence as unknown as OfficeScheduleRule,
                                lang,
                                tm,
                                data?.timezone,
                              )
                            : ""}
                          {s.target ? ` · ${roomName(s.target)}` : ""}
                        </div>
                      </td>
                      <td className="py-2 pr-3">
                        {s.owner_name || s.owner.replace(/^local:/, "")}
                      </td>
                      <td className="py-2 pr-3">
                        {s.state === "active" && s.next_due_local
                          ? boxTimeText(s.next_due_local, data?.timezone ?? "", s.next_due, tm)
                          : "—"}
                      </td>
                      <td className="py-2 pr-3">
                        {stateBadge(s, tm)}
                        {s.state === "paused" && (
                          <div className="mt-1 text-ink/50">
                            {skipReasonText(s.paused_reason, tm)}
                            {s.paused_by ? ` (${s.paused_by.replace(/^local:/, "")})` : ""}
                          </div>
                        )}
                      </td>
                      <td className="py-2 pr-3 text-ink/70">
                        {last ?? "—"}
                        {s.last?.at_local && (
                          <div className="text-ink/45">
                            {boxTimeText(s.last.at_local, data?.timezone ?? "", s.last.at, tm)}
                          </div>
                        )}
                      </td>
                      <td className="py-2 text-right">
                        {(s.state === "active" || s.state === "paused") && (
                          <Button
                            busy={busy === s.schedule_id}
                            disabled={!!busy}
                            onClick={() => void toggle(s)}
                          >
                            {s.state === "active" ? (
                              <Pause className="h-3.5 w-3.5" />
                            ) : (
                              <Play className="h-3.5 w-3.5" />
                            )}
                            {s.state === "active" ? tm("Pause") : tm("Resume")}
                          </Button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </Card>
  );
}
