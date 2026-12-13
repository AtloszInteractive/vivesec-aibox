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

function fill(text: string, values: Record<string, string | number>): string {
  return text.replace(/\{(\w+)\}/g, (all, key: string) =>
    key in values ? String(values[key]) : all,
  );
}

/** Month names in the UI language, January first. */
export function monthNames(lang: Lang, style: "short" | "long" = "long"): string[] {
  const format = new Intl.DateTimeFormat(LOCALES[lang] ?? "en-GB", {
    month: style,
    timeZone: "UTC",
  });
  return Array.from({ length: 12 }, (_, i) => format.format(new Date(Date.UTC(2024, i, 1))));
}

// "on the first Monday": Hungarian wants the possessive "-án/-én" form of the day.
const HU_ON_WEEKDAY = [
  "hétfőjén",
  "keddjén",
  "szerdáján",
  "csütörtökén",
  "péntekén",
  "szombatján",
  "vasárnapján",
];

const NTH_MONTHLY: Record<string, string> = {
  "1": "On the first {weekday} of each month, ready by {time}",
  "2": "On the second {weekday} of each month, ready by {time}",
  "3": "On the third {weekday} of each month, ready by {time}",
  "4": "On the fourth {weekday} of each month, ready by {time}",
  last: "On the last {weekday} of each month, ready by {time}",
};

const QUARTER_MONTH_DAY: Record<string, string> = {
  "1": "On day {day} of the first month of each quarter, ready by {time}",
  "2": "On day {day} of the second month of each quarter, ready by {time}",
  "3": "On day {day} of the third month of each quarter, ready by {time}",
};

const QUARTER_MONTH_LAST: Record<string, string> = {
  "1": "On the last day of the first month of each quarter, ready by {time}",
  "2": "On the last day of the second month of each quarter, ready by {time}",
  "3": "On the last day of the third month of each quarter, ready by {time}",
};

const EVERY: Record<string, [one: string, many: string]> = {
  day: ["Every day from {start}, ready by {time}", "Every {n} days from {start}, ready by {time}"],
  week: [
    "Every week from {start}, ready by {time}",
    "Every {n} weeks from {start}, ready by {time}",
  ],
  month: [
    "Every month from {start}, ready by {time}",
    "Every {n} months from {start}, ready by {time}",
  ],
  quarter: [
    "Every quarter from {start}, ready by {time}",
    "Every {n} quarters from {start}, ready by {time}",
  ],
};

/** The time zone of this browser ("Europe/Budapest"), "" when it does not tell. */
export function browserZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone ?? "";
  } catch {
    return "";
  }
}

/** `epoch` (seconds) as "YYYY-MM-DD HH:MM" in this browser's time zone. */
function browserLocalText(epoch: number): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(new Date(epoch * 1000));
  const get = (type: string) => parts.find((p) => p.type === type)?.value ?? "";
  return `${get("year")}-${get("month")}-${get("day")} ${get("hour")}:${get("minute")}`;
}

/** A time the box wrote in its own zone ("2026-12-14 07:00"), always with that zone
 *  ("2026-12-14 07:00, Europe/Berlin"), and the viewer's own time next to it when the
 *  browser's clock reads differently at that moment (`epoch`: seconds, when known). */
export function boxTimeText(
  local: string,
  zone: string,
  epoch: number | null | undefined,
  tm: Tm,
): string {
  const box = zone ? `${local}, ${zone}` : local;
  if (typeof epoch !== "number" || !Number.isFinite(epoch)) return box;
  const mine = browserLocalText(epoch);
  if (!mine || mine === local) return box;
  const zoneName = browserZone();
  return fill(tm("{time} (your time: {local})"), {
    time: box,
    local: zoneName ? `${mine}, ${zoneName}` : mine,
  });
}

/** The sentence of the rule's frequency and time ("Every day, ready by 07:00, Europe/Berlin"). */
function mainText(rule: OfficeScheduleRule, lang: Lang, tm: Tm, zone?: string): string {
  const time = rule.time && zone ? `${rule.time}, ${zone}` : rule.time || "";
  const names = weekdayNames(lang);
  const long = weekdayNames(lang, "long");
  switch (rule.freq) {
    case "once":
      return fill(tm("Once on {date}, ready by {time}"), { date: rule.date ?? "", time });
    case "weekly": {
      const days = (rule.days ?? [])
        .map((d) => names[d])
        .filter(Boolean)
        .join(", ");
      return fill(tm("Weekly on {days}, ready by {time}"), { days, time });
    }
    case "monthly": {
      if (rule.workday) {
        return fill(
          tm(
            rule.workday === "last"
              ? "On the last working day of each month, ready by {time}"
              : "On the first working day of each month, ready by {time}",
          ),
          { time },
        );
      }
      if (rule.nth !== undefined) {
        const weekday = rule.weekday ?? 0;
        const name = lang === "HU" ? HU_ON_WEEKDAY[weekday] : long[weekday];
        return fill(tm(NTH_MONTHLY[String(rule.nth)] ?? NTH_MONTHLY["1"]), {
          weekday: name ?? "",
          time,
        });
      }
      if (rule.day === "last") {
        return fill(tm("On the last day of each month, ready by {time}"), { time });
      }
      return fill(tm("Monthly on day {day}, ready by {time}"), { day: rule.day ?? "", time });
    }
    case "quarterly": {
      if (rule.workday) {
        return fill(
          tm(
            rule.workday === "last"
              ? "On the last working day of each quarter, ready by {time}"
              : "On the first working day of each quarter, ready by {time}",
          ),
          { time },
        );
      }
      if (rule.month !== undefined) {
        const key = String(rule.month);
        return rule.day === "last"
          ? fill(tm(QUARTER_MONTH_LAST[key] ?? QUARTER_MONTH_LAST["1"]), { time })
          : fill(tm(QUARTER_MONTH_DAY[key] ?? QUARTER_MONTH_DAY["1"]), {
              day: rule.day ?? "",
              time,
            });
      }
      return rule.day_of_quarter === "last"
        ? fill(tm("On the last day of each quarter, ready by {time}"), { time })
        : fill(tm("On day {n} of each quarter, ready by {time}"), {
            n: rule.day_of_quarter ?? "",
            time,
          });
    }
    case "yearly": {
      const month = monthNames(lang)[(rule.month ?? 1) - 1] ?? "";
      return rule.day === "last"
        ? fill(tm("Every year on the last day of {month}, ready by {time}"), { month, time })
        : fill(tm("Every year on {month} {day}, ready by {time}"), {
            month,
            day: rule.day ?? "",
            time,
          });
    }
    case "custom": {
      const [one, many] = EVERY[rule.unit ?? "day"] ?? EVERY.day;
      const every = rule.every ?? 1;
      return fill(tm(every === 1 ? one : many), { n: every, start: rule.start ?? "", time });
    }
    case "dates": {
      const dates = rule.dates ?? [];
      const shown = dates.slice(0, 3).join(", ");
      return dates.length > 3
        ? fill(tm("On these dates: {dates} and {n} more, ready by {time}"), {
            dates: shown,
            n: dates.length - 3,
            time,
          })
        : fill(tm("On these dates: {dates}, ready by {time}"), { dates: shown, time });
    }
    default:
      return rule.weekdays_only
        ? fill(tm("Monday to Friday, ready by {time}"), { time })
        : fill(tm("Every day, ready by {time}"), { time });
  }
}

/** What happens on a rest day, and when the schedule ends (nothing for a default). */
function extraTexts(rule: OfficeScheduleRule, tm: Tm): string[] {
  const out: string[] = [];
  if (rule.holiday === "previous") {
    out.push(tm("On a rest day it runs on the previous working day."));
  } else if (rule.holiday === "next") {
    out.push(tm("On a rest day it runs on the next working day."));
  } else if (rule.holiday === "skip") {
    out.push(tm("On a rest day it is skipped."));
  }
  const end = rule.end;
  if (end?.type === "until") {
    out.push(fill(tm("Ends on {date}."), { date: end.date }));
  } else if (end?.type === "count") {
    out.push(
      end.count === 1
        ? tm("Ends after 1 run.")
        : fill(tm("Ends after {n} runs."), { n: end.count }),
    );
  }
  return out;
}

/** "Every day, ready by 07:00" and its kin: the frequency, then a sentence for a
 *  rest-day rule and one for the end. A rule stored before those existed reads as before. */
export function ruleText(rule: OfficeScheduleRule, lang: Lang, tm: Tm, zone?: string): string {
  const extras = extraTexts(rule, tm);
  const main = mainText(rule, lang, tm, zone);
  return extras.length ? `${main}. ${extras.join(" ")}` : main;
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
    case "box_shutting_down":
      return tm("the AI Box was shutting down");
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
