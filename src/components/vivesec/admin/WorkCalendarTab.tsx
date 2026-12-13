// The calendar of working days the schedules use (F2): weekends, the statutory
// holidays and the days the yearly decree moves are in the box's kit; the
// administrator adds, per year, further rest days and working days (a moved
// Saturday), which apply at once. The box refuses the whole list for a date that
// is not of its year or is on both lists (the answer's `detail` says which).

import { useCallback, useEffect, useMemo, useState } from "react";
import { CalendarDays, Plus, RefreshCw, X } from "lucide-react";

import {
  readWorkCalendar,
  saveWorkCalendar,
  type WorkCalendar,
  type WorkCalendarAdmin,
  type WorkCalendarYear,
} from "@/lib/auth/admin-client";
import { useLang } from "../i18n";
import { weekdayNames } from "../schedule-text";
import { Badge, Button, Card, Notice, errorText, fill, formatTime } from "./ui";

type Days = { holidays: string[]; workdays: string[] };
type Edits = Record<string, Days>;

const FIELD =
  "rounded-lg border border-ink/15 bg-ink/5 px-2 py-1 text-xs text-ink outline-none focus:border-brand-soft";
const FIRST_YEAR = 2000;
const LAST_YEAR = 2100;

function editsOf(data: WorkCalendar | null): Edits {
  const out: Edits = {};
  for (const year of data?.years ?? []) {
    const own = year.admin;
    if (own && (own.holidays.length || own.workdays.length)) {
      out[String(year.year)] = { holidays: [...own.holidays], workdays: [...own.workdays] };
    }
  }
  return out;
}

/** Only the years that hold a day: what the box stores and compares. */
function compact(edits: Edits): WorkCalendarAdmin {
  const out: WorkCalendarAdmin = {};
  for (const [year, days] of Object.entries(edits)) {
    if (days.holidays.length || days.workdays.length) {
      out[year] = { holidays: [...days.holidays].sort(), workdays: [...days.workdays].sort() };
    }
  }
  return out;
}

const STATUS: Record<WorkCalendarYear["status"], [string, "ok" | "warn" | "neutral"]> = {
  verified: ["Decree checked", "ok"],
  unverified: ["Decree not published yet", "warn"],
  computed: ["Statutory days only", "neutral"],
};

function DayList({
  label,
  year,
  days,
  onChange,
}: {
  label: string;
  year: number;
  days: string[];
  onChange: (days: string[]) => void;
}) {
  const { tm, lang } = useLang();
  const names = weekdayNames(lang);
  const [pending, setPending] = useState("");
  const outside = pending !== "" && !pending.startsWith(`${year}-`);
  const add = () => {
    if (!pending || outside || days.includes(pending)) return;
    onChange([...days, pending].sort());
    setPending("");
  };
  const weekday = (date: string) => names[(new Date(`${date}T00:00:00Z`).getUTCDay() + 6) % 7];
  return (
    <div className="space-y-1.5">
      <div className="text-[11px] font-medium text-ink/65">{label}</div>
      <div className="flex flex-wrap items-center gap-2">
        <input
          type="date"
          value={pending}
          min={`${year}-01-01`}
          max={`${year}-12-31`}
          aria-label={label}
          onChange={(e) => setPending(e.target.value)}
          className={FIELD}
        />
        <Button onClick={add} disabled={!pending || outside}>
          <Plus className="h-3.5 w-3.5" />
          {tm("Add")}
        </Button>
        {outside && (
          <span className="text-[11px] text-rose-700 dark:text-rose-300">
            {fill(tm("The date must be in {year}."), { year })}
          </span>
        )}
      </div>
      {days.length > 0 && (
        <div className="flex flex-wrap gap-1">
          {days.map((date) => (
            <span
              key={date}
              className="inline-flex items-center gap-1 rounded-full border border-ink/15 px-2 py-0.5 text-[11px]"
            >
              {date} {weekday(date)}
              <button
                type="button"
                aria-label={tm("Remove")}
                onClick={() => onChange(days.filter((d) => d !== date))}
                className="text-ink/45 hover:text-ink"
              >
                <X className="h-3 w-3" />
              </button>
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

function YearCard({
  year,
  view,
  days,
  onChange,
  disabled,
}: {
  year: number;
  view: WorkCalendarYear | undefined;
  days: Days;
  onChange: (days: Days) => void;
  disabled: boolean;
}) {
  const { tm, lang } = useLang();
  const [label, tone] = STATUS[view?.status ?? "computed"];
  const note =
    typeof view?.note === "object" && view.note
      ? (view.note[lang.toLowerCase() as "en" | "hu" | "da" | "de"] ?? view.note.en)
      : view?.note;
  const listed = (items: { date: string }[]) => items.map((d) => d.date).join(", ");
  return (
    <div className="space-y-2.5 rounded-xl border border-ink/10 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm font-semibold">{year}</span>
        <Badge tone={tone}>{tm(label)}</Badge>
        {view?.source && (
          <span className="text-[11px] text-ink/50">
            {view.source}
            {view.in_force
              ? `, ${fill(tm("version in force {range}"), { range: view.in_force })}`
              : ""}
          </span>
        )}
      </div>
      {note && <p className="text-[11px] text-ink/55">{note}</p>}
      {view && view.rest_days.length > 0 && (
        <p className="text-[11px] text-ink/60">
          <span className="font-medium">{tm("Rest days on weekdays (decree)")}:</span>{" "}
          {listed(view.rest_days)}
        </p>
      )}
      {view && view.working_weekend_days.length > 0 && (
        <p className="text-[11px] text-ink/60">
          <span className="font-medium">{tm("Working weekend days (decree)")}:</span>{" "}
          {listed(view.working_weekend_days)}
        </p>
      )}
      <fieldset disabled={disabled} className="grid gap-3 sm:grid-cols-2">
        <DayList
          label={tm("Further rest days")}
          year={year}
          days={days.holidays}
          onChange={(holidays) => onChange({ ...days, holidays })}
        />
        <DayList
          label={tm("Further working days")}
          year={year}
          days={days.workdays}
          onChange={(workdays) => onChange({ ...days, workdays })}
        />
      </fieldset>
    </div>
  );
}

export function WorkCalendarTab() {
  const { tm, lang } = useLang();
  const [data, setData] = useState<WorkCalendar | null>(null);
  const [edits, setEdits] = useState<Edits>({});
  const [added, setAdded] = useState<number[]>([]);
  const [newYear, setNewYear] = useState("");
  const [busy, setBusy] = useState<"load" | "save" | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    setBusy("load");
    setError("");
    try {
      const fresh = await readWorkCalendar();
      setData(fresh);
      setEdits(editsOf(fresh));
      setAdded([]);
    } catch (err) {
      setError(errorText(err, tm));
    } finally {
      setBusy(null);
    }
  }, [tm]);

  useEffect(() => {
    void load();
  }, [load]);

  const saved = useMemo(() => JSON.stringify(compact(editsOf(data))), [data]);
  const dirty = JSON.stringify(compact(edits)) !== saved;
  const years = useMemo(() => {
    const all = new Set<number>([...(data?.years ?? []).map((y) => y.year), ...added]);
    for (const year of Object.keys(edits)) all.add(Number(year));
    return [...all].sort((a, b) => a - b);
  }, [data, added, edits]);
  const viewOf = (year: number) => data?.years.find((y) => y.year === year);
  const wanted = Number(newYear);
  const yearOk =
    Number.isInteger(wanted) &&
    wanted >= FIRST_YEAR &&
    wanted <= LAST_YEAR &&
    !years.includes(wanted);

  async function save() {
    setBusy("save");
    setError("");
    setNotice("");
    try {
      const fresh = await saveWorkCalendar(compact(edits));
      setData(fresh);
      setEdits(editsOf(fresh));
      setAdded([]);
      setNotice(
        fresh.schedules_moved
          ? fill(tm("Saved. The next run of {n} waiting schedules was recalculated."), {
              n: fresh.schedules_moved,
            })
          : tm("Saved."),
      );
    } catch (err) {
      setError(errorText(err, tm));
    } finally {
      setBusy(null);
    }
  }

  return (
    <Card
      title={tm("Work calendar")}
      icon={<CalendarDays className="h-4 w-4" />}
      actions={
        <Button busy={busy === "load"} onClick={() => void load()} disabled={busy !== null}>
          <RefreshCw className="h-3.5 w-3.5" />
          {tm("Refresh")}
        </Button>
      }
    >
      <p className="mb-3 text-xs text-ink/60">
        {tm(
          "Scheduled tasks use this calendar to find working days: weekends, the statutory holidays and the days the yearly decree moves are built in. Add the rest days and working days a year still lacks; they apply at once.",
        )}
      </p>
      {data && !data.configured && (
        <Notice tone="warn">
          {tm("The work calendar is not set up on this box, so it cannot be changed here.")}
        </Notice>
      )}
      {error && <Notice tone="error">{error}</Notice>}
      {notice && <Notice tone="ok">{notice}</Notice>}
      <div className="mt-3 space-y-3">
        {years.map((year) => (
          <YearCard
            key={year}
            year={year}
            view={viewOf(year)}
            days={edits[String(year)] ?? { holidays: [], workdays: [] }}
            onChange={(days) => setEdits((current) => ({ ...current, [String(year)]: days }))}
            disabled={!data?.configured || busy !== null}
          />
        ))}
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <input
          type="number"
          min={FIRST_YEAR}
          max={LAST_YEAR}
          value={newYear}
          placeholder={tm("Year")}
          aria-label={tm("Year")}
          onChange={(e) => setNewYear(e.target.value)}
          className={`${FIELD} w-24`}
        />
        <Button
          disabled={!yearOk || !data?.configured || busy !== null}
          onClick={() => {
            setAdded((current) => [...current, wanted]);
            setNewYear("");
          }}
        >
          <Plus className="h-3.5 w-3.5" />
          {tm("Add year")}
        </Button>
        <div className="ml-auto flex items-center gap-3">
          {data?.updated_by && data.updated ? (
            <span className="text-[11px] text-ink/50">
              {fill(tm("Last saved by {user}, {time}"), {
                user: data.updated_by,
                time: formatTime(data.updated, lang),
              })}
            </span>
          ) : null}
          <Button
            kind="primary"
            busy={busy === "save"}
            disabled={!dirty || !data?.configured || busy !== null}
            onClick={() => void save()}
          >
            {tm("Save")}
          </Button>
        </div>
      </div>
    </Card>
  );
}
