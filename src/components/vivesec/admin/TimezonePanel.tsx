// The time zone of the AI Box (AI26), on the overview page. One zone per
// machine: every app's administration page shows and sets the same. The page
// only asks; the AI Box's root service checks the zone, writes it into
// matrix.conf, sets the host and restarts the apps with it.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Globe2 } from "lucide-react";

import {
  AdminError,
  browserTimezone,
  readTimezone,
  setTimezone,
  type TimezoneView,
} from "@/lib/auth/admin-client";
import { useLang } from "../i18n";
import { Button, Notice, SelectField, errorText, fill } from "./ui";

export const TIMEZONE_HOST_ERROR: Record<string, string> = {
  busy: "An update of the AI Box was being installed. Try again when it is finished.",
  unknown_zone: "The AI Box does not know this time zone.",
  unknown_request: "The request could not be read. Try again.",
  unreadable_request: "The request could not be read. Try again.",
  apply_failed: "The time zone could not be applied. The previous zone stays in use.",
};

const POLL_MS = 3000;

export function isoTime(value: string | null | undefined, lang: string): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString(lang);
}

/** The zones to choose from: the host's list, else what this browser knows. */
function zoneOptions(view: TimezoneView | null): string[] {
  if (view?.zones.length) return view.zones;
  const intl = Intl as unknown as { supportedValuesOf?: (key: string) => string[] };
  try {
    return intl.supportedValuesOf?.("timeZone") ?? [];
  } catch {
    return [];
  }
}

export function timezoneRequestError(err: unknown, tm: (s: string) => string): string {
  if (err instanceof AdminError && err.code === "request_pending")
    return tm("A time zone change is already waiting.");
  return errorText(err, tm);
}

export function TimezonePanel({ onChanged }: { onChanged: () => void }) {
  const { tm, lang } = useLang();
  const [view, setView] = useState<TimezoneView | null>(null);
  const [choice, setChoice] = useState("");
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);
  // Set from the request until the host finished: the apps restart meanwhile.
  const waiting = useRef(false);
  const [restarting, setRestarting] = useState(false);
  const browser = browserTimezone();

  const load = useCallback(async () => {
    try {
      const next = await readTimezone();
      setView(next);
      const active = next.available && (!!next.pending || next.status === "running");
      if (waiting.current && !active) {
        waiting.current = false;
        setRestarting(false);
        onChanged();
      }
    } catch {
      // While the apps restart the adapter does not answer: keep waiting.
      if (!waiting.current) setView(null);
    }
  }, [onChanged]);

  useEffect(() => {
    void load();
  }, [load]);

  const active = restarting || (!!view?.available && (!!view.pending || view.status === "running"));
  useEffect(() => {
    if (!active) return;
    const timer = window.setInterval(() => void load(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [active, load]);

  const options = useMemo(() => zoneOptions(view), [view]);
  useEffect(() => {
    if (!view || choice) return;
    const offer = !view.confirmed && browser && options.includes(browser) ? browser : view.zone;
    setChoice(offer ?? "");
  }, [view, options, browser, choice]);

  if (!view) return null;
  const zone = view.zone ?? "—";

  if (!view.available) {
    return (
      <p className="mt-2 text-[11px] text-ink/50">
        {fill(
          tm(
            "Time zone of the AI Box: {zone}. It is set at installation on this AI Box (MATRIX_TIMEZONE).",
          ),
          { zone },
        )}
      </p>
    );
  }

  async function submit() {
    if (!choice) return;
    setBusy(true);
    setFeedback(null);
    try {
      const next = await setTimezone(choice);
      setView(next);
      waiting.current = true;
      setRestarting(true);
    } catch (err) {
      setFeedback(timezoneRequestError(err, tm));
    } finally {
      setBusy(false);
    }
  }

  const changes = !!choice && choice !== view.zone;
  const locked = busy || active;

  return (
    <div className="mt-3 space-y-2 border-t border-ink/10 pt-3 text-xs">
      <p className="flex items-center gap-1.5 font-medium text-ink/80">
        <Globe2 className="h-3.5 w-3.5" />
        {fill(tm("Time zone of the AI Box: {zone}"), { zone })}
      </p>
      {view.confirmed ? (
        <p className="text-[11px] text-ink/60">
          {fill(tm("Confirmed by {user} ({time})."), {
            user: view.confirmed_by ?? "—",
            time: isoTime(view.confirmed_at, lang),
          })}
        </p>
      ) : (
        <Notice tone="warn">
          {fill(
            tm(
              "No administrator has set the time zone yet. The AI Box runs in {zone}, the zone of its installation; schedules, case numbers and document time stamps follow it. Confirm it or choose the zone of the customer's site.",
            ),
            { zone },
          )}
        </Notice>
      )}
      {view.running_zone && view.zone && view.running_zone !== view.zone && !active && (
        <p className="text-[11px] text-amber-800/90 dark:text-amber-100/90">
          {fill(tm("This app still runs in {zone}; it takes the new zone when it restarts."), {
            zone: view.running_zone,
          })}
        </p>
      )}
      {view.status === "failed" && view.error && !active && (
        <Notice tone="error">
          {TIMEZONE_HOST_ERROR[view.error]
            ? tm(TIMEZONE_HOST_ERROR[view.error])
            : tm("The request failed.")}
        </Notice>
      )}
      {active && (
        <Notice tone="warn">
          {view.pending?.stuck
            ? fill(
                tm(
                  "The request has waited {n} s. The time zone service of the AI Box may not run (vivesec-matrix-timezone).",
                ),
                { n: view.pending.since_seconds },
              )
            : tm(
                "The AI Box is setting the time zone. Its apps restart, which takes about a minute; this page follows by itself.",
              )}
        </Notice>
      )}
      {options.length > 0 && (
        <SelectField
          label={tm("Time zone")}
          value={choice}
          options={options.map((name) => ({ value: name, label: name.replace(/_/g, " ") }))}
          onChange={(value) => setChoice(value)}
        />
      )}
      {browser && (
        <p className="text-[11px] text-ink/50">
          {fill(tm("This computer is in {zone}."), { zone: browser })}
        </p>
      )}
      {changes && (
        <p className="text-[11px] text-amber-800/90 dark:text-amber-100/90">
          {tm(
            "Changing the zone sets it for the whole AI Box (every app) and restarts the apps for about a minute: running tasks may be interrupted.",
          )}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button
          kind="primary"
          busy={busy}
          disabled={locked || !choice || (!changes && view.confirmed)}
          onClick={() => void submit()}
        >
          {changes
            ? fill(tm("Set {zone}"), { zone: choice })
            : fill(tm("Confirm {zone}"), { zone: choice || zone })}
        </Button>
      </div>
      {feedback && <Notice tone="error">{feedback}</Notice>}
    </div>
  );
}
