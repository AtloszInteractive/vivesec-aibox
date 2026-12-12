/* F2: the state of the schedule dialog and its conversion to and from the box's rule
   (adapter/README.md, "Schedule rules"). The form's frequencies are not the rule's
   one to one: "weekdays" is a daily rule with `weekdays_only`, "custom" is `custom`
   (every N units) or `dates`. A default (`holiday: none`, an end that never comes)
   is not written, as the box does not write it back. Pure functions, no React. */

import type { OfficeScheduleRule, ScheduleDay, ScheduleEnd } from "@/lib/api/rag.functions";

export type Frequency =
  | "once"
  | "daily"
  | "weekdays"
  | "weekly"
  | "monthly"
  | "quarterly"
  | "yearly"
  | "custom";

export type Unit = "day" | "week" | "month" | "quarter";

/** How many of a unit "every N" may count (the box's limits). */
export const UNIT_LIMITS: Record<Unit, number> = { day: 366, week: 104, month: 24, quarter: 8 };
export const MAX_DATES = 366;

export type Output = "template" | "docx" | "xlsx" | "pptx";

/** The rule part of the form. */
export type RuleDraft = {
  freq: Frequency;
  time: string;
  /** once */
  date: string;
  /** weekly */
  days: number[];
  /** monthly: a day, the N-th weekday, or a working day */
  monthly: "day" | "nth" | "workday";
  day: ScheduleDay;
  nth: number | "last";
  weekday: number;
  workday: "first" | "last";
  /** quarterly: the N-th day of the quarter, a day of one of its months, or a working day */
  quarterly: "day_of_quarter" | "month_day" | "workday";
  dayOfQuarter: ScheduleDay;
  quarterMonth: number;
  /** yearly */
  month: number;
  /** custom: every N units from a start, or a list of dates */
  custom: "every" | "dates";
  every: number;
  unit: Unit;
  start: string;
  dates: string[];
  holiday: "none" | "previous" | "next" | "skip";
  endType: ScheduleEnd["type"];
  endDate: string;
  endCount: number;
};

/** The whole form: the rule, and where and how the result is saved. */
export type Draft = RuleDraft & { output: Output; target: string };

export function isoDate(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

function inDays(days: number): string {
  const date = new Date();
  date.setDate(date.getDate() + days);
  return isoDate(date);
}

function ruleDraftOf(rule: OfficeScheduleRule | null): RuleDraft {
  const draft: RuleDraft = {
    freq: "daily",
    time: rule?.time || "07:00",
    date: inDays(1),
    days: [0],
    monthly: "day",
    day: 1,
    nth: 1,
    weekday: 0,
    workday: "last",
    quarterly: "workday",
    dayOfQuarter: 1,
    quarterMonth: 1,
    month: 1,
    custom: "every",
    every: 2,
    unit: "week",
    start: inDays(1),
    dates: [],
    holiday: "none",
    endType: "never",
    endDate: "",
    endCount: 12,
  };
  if (!rule) return draft;
  switch (rule.freq) {
    case "once":
      draft.freq = "once";
      draft.date = rule.date ?? draft.date;
      break;
    case "weekly":
      draft.freq = "weekly";
      if (rule.days?.length) draft.days = [...rule.days];
      break;
    case "monthly":
      draft.freq = "monthly";
      if (rule.workday) {
        draft.monthly = "workday";
        draft.workday = rule.workday;
      } else if (rule.nth !== undefined) {
        draft.monthly = "nth";
        draft.nth = rule.nth;
        draft.weekday = rule.weekday ?? 0;
      } else {
        draft.day = rule.day ?? 1;
      }
      break;
    case "quarterly":
      draft.freq = "quarterly";
      if (rule.workday) {
        draft.workday = rule.workday;
      } else if (rule.month !== undefined) {
        draft.quarterly = "month_day";
        draft.quarterMonth = rule.month;
        draft.day = rule.day ?? 1;
      } else {
        draft.quarterly = "day_of_quarter";
        draft.dayOfQuarter = rule.day_of_quarter ?? 1;
      }
      break;
    case "yearly":
      draft.freq = "yearly";
      draft.month = rule.month ?? 1;
      draft.day = rule.day ?? 1;
      break;
    case "custom":
      draft.freq = "custom";
      draft.every = rule.every ?? 1;
      draft.unit = rule.unit ?? "day";
      draft.start = rule.start ?? draft.start;
      break;
    case "dates":
      draft.freq = "custom";
      draft.custom = "dates";
      draft.dates = [...(rule.dates ?? [])];
      break;
    default:
      draft.freq = rule.weekdays_only ? "weekdays" : "daily";
  }
  draft.holiday = rule.holiday ?? "none";
  if (rule.end) {
    draft.endType = rule.end.type;
    if (rule.end.type === "until") draft.endDate = rule.end.date;
    if (rule.end.type === "count") draft.endCount = rule.end.count;
  }
  return draft;
}

export function draftOf(rule: OfficeScheduleRule | null, output: Output, target: string): Draft {
  return { ...ruleDraftOf(rule), output, target };
}

/** A rule that picks working days itself: a rest-day choice would never apply. */
export function selectsWorkday(draft: RuleDraft): boolean {
  return (
    (draft.freq === "monthly" && draft.monthly === "workday") ||
    (draft.freq === "quarterly" && draft.quarterly === "workday")
  );
}

export function ruleOf(draft: RuleDraft): OfficeScheduleRule {
  const { time } = draft;
  let rule: OfficeScheduleRule;
  switch (draft.freq) {
    case "once":
      rule = { freq: "once", time, date: draft.date };
      break;
    case "weekdays":
      rule = { freq: "daily", time, weekdays_only: true };
      break;
    case "weekly":
      rule = { freq: "weekly", time, days: [...draft.days].sort() };
      break;
    case "monthly":
      rule =
        draft.monthly === "workday"
          ? { freq: "monthly", time, workday: draft.workday }
          : draft.monthly === "nth"
            ? { freq: "monthly", time, nth: draft.nth, weekday: draft.weekday }
            : { freq: "monthly", time, day: draft.day };
      break;
    case "quarterly":
      rule =
        draft.quarterly === "workday"
          ? { freq: "quarterly", time, workday: draft.workday }
          : draft.quarterly === "month_day"
            ? { freq: "quarterly", time, month: draft.quarterMonth, day: draft.day }
            : { freq: "quarterly", time, day_of_quarter: draft.dayOfQuarter };
      break;
    case "yearly":
      rule = { freq: "yearly", time, month: draft.month, day: draft.day };
      break;
    case "custom":
      rule =
        draft.custom === "dates"
          ? { freq: "dates", time, dates: [...new Set(draft.dates)].sort() }
          : { freq: "custom", time, every: draft.every, unit: draft.unit, start: draft.start };
      break;
    default:
      rule = { freq: "daily", time };
  }
  if (draft.holiday !== "none" && !selectsWorkday(draft)) rule.holiday = draft.holiday;
  if (draft.endType === "until") rule.end = { type: "until", date: draft.endDate };
  else if (draft.endType === "count") rule.end = { type: "count", count: draft.endCount };
  return rule;
}

export function minutesOf(time: string) {
  const [h, m] = time.split(":").map((part) => Number(part));
  return (h || 0) * 60 + (m || 0);
}

const DATE = /^\d{4}-\d{2}-\d{2}$/;

/** Whether the form holds a rule the box may accept (the box checks it again). */
export function valid(draft: RuleDraft): boolean {
  if (!/^\d{2}:\d{2}$/.test(draft.time) || minutesOf(draft.time) % 5 !== 0) return false;
  if (draft.freq === "once" && !DATE.test(draft.date)) return false;
  if (draft.freq === "weekly" && draft.days.length === 0) return false;
  if (draft.freq === "custom") {
    if (draft.custom === "dates") {
      if (draft.dates.length === 0 || draft.dates.length > MAX_DATES) return false;
    } else if (
      !Number.isInteger(draft.every) ||
      draft.every < 1 ||
      draft.every > UNIT_LIMITS[draft.unit] ||
      !DATE.test(draft.start)
    ) {
      return false;
    }
  }
  if (draft.endType === "until" && !DATE.test(draft.endDate)) return false;
  if (draft.endType === "count" && !(Number.isInteger(draft.endCount) && draft.endCount >= 1)) {
    return false;
  }
  return true;
}
