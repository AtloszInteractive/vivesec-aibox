/* F2 (R-M12): the words of a scheduled task — its rule, the outcome of a run and
   why a run did not happen. Plain functions, shared by the task panel, the
   schedule list and the job list's notices. Weekday names come from Intl in the
   UI language, so they need no dictionary entry. */

import type { Lang } from "./i18n";
import type { OfficeScheduleRule, OfficeScheduleRun } from "@/lib/api/rag.functions";

type Tm = (text: string) => string;

const LOCALES: Record<Lang, string> = { EN: "en-GB", HU: "hu-HU", DA: "da-DK", DE: "de-DE" };

/** Monday-first weekday names in the UI language. */
export function weekdayNames(lang: Lang, style: "short" | "long" = "short"): string[] {
  const format = new Intl.DateTimeFormat(LOCALES[lang] ?? "en-GB", {
    weekday: style,
    timeZone: "UTC",
  });
  // 2024-01-01 was a Monday.
  return Array.from({ length: 7 }, (_, i) => format.format(new Date(Date.UTC(2024, 0, 1 + i))));
}

/** "Every day, ready by 07:00" and its kin. */
export function ruleText(rule: OfficeScheduleRule, lang: Lang, tm: Tm): string {
  const time = rule.time || "";
  if (rule.freq === "weekly") {
    const names = weekdayNames(lang);
    const days = (rule.days ?? [])
      .map((d) => names[d])
      .filter(Boolean)
      .join(", ");
    return tm("Weekly on {days}, ready by {time}").replace("{days}", days).replace("{time}", time);
  }
  if (rule.freq === "monthly") {
    if (rule.day === "last") {
      return tm("On the last day of each month, ready by {time}").replace("{time}", time);
    }
    return tm("Monthly on day {day}, ready by {time}")
      .replace("{day}", String(rule.day ?? ""))
      .replace("{time}", time);
  }
  return rule.weekdays_only
    ? tm("Monday to Friday, ready by {time}").replace("{time}", time)
    : tm("Every day, ready by {time}").replace("{time}", time);
}

/** Why a scheduled run did not happen (or a schedule paused). */
export function skipReasonText(reason: string | null | undefined, tm: Tm): string {
  switch (reason) {
    case "missed":
      return tm("the box was off at the time");
    case "overlap":
      return tm("the previous run was still going");
    case "out_of_scope":
      return tm("you no longer have access to a drive of the task");
    case "user_locked":
      return tm("your access is locked");
    case "source_unavailable":
      return tm("the files could not be reached");
    case "lifecycle_unavailable":
      return tm("your access could not be checked");
    case "queue_full":
      return tm("too many tasks were waiting");
    case "user":
      return tm("paused by you");
    case "admin":
      return tm("paused by an administrator");
    case "case_number_unavailable":
      return tm("no case number could be issued");
    default:
      return reason ? reason : tm("unknown reason");
  }
}

/** How a scheduled run ended, in one sentence (`path`: where it was saved, shown). */
export function scheduleOutcomeText(
  run: OfficeScheduleRun | null | undefined,
  tm: Tm,
  path?: string,
): string | null {
  if (!run?.outcome) return null;
  switch (run.outcome) {
    case "saved":
      return path
        ? tm("Scheduled task completed and saved: {path}").replace("{path}", path)
        : tm("Scheduled task completed and saved.");
    case "stored":
      return run.redeliver && !run.redeliver.gave_up
        ? tm(
            "Scheduled task completed; the drive could not be reached, so the box sends it there when the connection is back. You can also download it.",
          )
        : tm("Scheduled task completed, but it could not be saved to the drive: download it.");
    case "partial":
      return tm("Scheduled task: partial result, review and approve it.");
    case "question":
      return tm("The scheduled task asked a question: answer it and it continues.");
    case "not_saved":
      return tm("Scheduled task completed, but it was not saved: open it to save it.");
    case "skipped":
      return (run.count ?? 1) > 1
        ? tm("The scheduled task did not run {n} times: {reason}.")
            .replace("{n}", String(run.count))
            .replace("{reason}", skipReasonText(run.reason, tm))
        : tm("The scheduled task did not run: {reason}.").replace(
            "{reason}",
            skipReasonText(run.reason, tm),
          );
    case "interrupted":
      return tm("The scheduled task was interrupted (the box restarted).");
    default:
      return tm("The scheduled task did not complete.");
  }
}

/** "Completed late (08:14)" for a run that ended after its ready-by time. */
export function lateText(run: OfficeScheduleRun | null | undefined, tm: Tm): string | null {
  if (!run?.late || !run.finished) return null;
  const at = new Date(run.finished * 1000);
  const time = `${String(at.getHours()).padStart(2, "0")}:${String(at.getMinutes()).padStart(2, "0")}`;
  return tm("Completed late ({time})").replace("{time}", time);
}
