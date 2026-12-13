// AI26: while no administrator has set the time zone of the AI Box, an
// administrator is offered the zone of their browser (never set by itself).
// Shown over the app after sign-in and on top of the administration page.

import { useState } from "react";
import { Globe2, X } from "lucide-react";

import { browserTimezone, setTimezone, type TimezoneSummary } from "@/lib/auth/admin-client";
import { useLang } from "../i18n";
import { timezoneRequestError } from "./TimezonePanel";
import { Button, fill } from "./ui";

/** Whether the offer applies to this state. */
export function offersTimezone(zone: TimezoneSummary | null | undefined): boolean {
  return !!zone?.available && !zone.confirmed && !zone.pending && zone.status !== "running";
}

export function TimezoneOffer({
  zone,
  onDone,
  onOther,
  onLater,
}: {
  zone: TimezoneSummary;
  /** After the request was handed to the AI Box. */
  onDone: () => void;
  /** Open the setting to choose another zone. */
  onOther?: () => void;
  /** Hide the offer for now. */
  onLater?: () => void;
}) {
  const { tm } = useLang();
  const browser = browserTimezone();
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const current = zone.zone ?? "—";

  async function use(name: string) {
    setBusy(true);
    setError(null);
    try {
      await setTimezone(name);
      setSent(name);
      onDone();
    } catch (err) {
      setError(timezoneRequestError(err, tm));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      role="status"
      className="rounded-xl border border-amber-400/40 bg-amber-500/10 p-3 text-xs text-ink/85"
    >
      <div className="flex items-start gap-2">
        <Globe2 className="mt-0.5 h-4 w-4 shrink-0 text-amber-700 dark:text-amber-200" />
        <div className="min-w-0 flex-1 space-y-2">
          <p className="font-medium">{tm("Set the time zone of the AI Box")}</p>
          {sent ? (
            <p>
              {fill(
                tm("The AI Box is setting {zone}. Its apps restart, which takes about a minute."),
                { zone: sent },
              )}
            </p>
          ) : (
            <>
              <p>
                {browser
                  ? fill(
                      tm(
                        "It runs in {zone}, the zone of its installation. This computer is in {browser}. Schedules, case numbers and document time stamps follow the zone of the AI Box.",
                      ),
                      { zone: current, browser },
                    )
                  : fill(
                      tm(
                        "It runs in {zone}, the zone of its installation. Schedules, case numbers and document time stamps follow the zone of the AI Box.",
                      ),
                      { zone: current },
                    )}
              </p>
              <div className="flex flex-wrap gap-2">
                {browser && (
                  <Button kind="primary" busy={busy} onClick={() => void use(browser)}>
                    {browser === zone.zone
                      ? fill(tm("Confirm {zone}"), { zone: browser })
                      : fill(tm("Use {zone}"), { zone: browser })}
                  </Button>
                )}
                {onOther && (
                  <Button disabled={busy} onClick={onOther}>
                    {tm("Choose another zone")}
                  </Button>
                )}
              </div>
              {error && <p className="text-rose-800 dark:text-rose-200">{error}</p>}
            </>
          )}
        </div>
        {onLater && (
          <button
            type="button"
            onClick={onLater}
            title={tm("Later")}
            aria-label={tm("Later")}
            className="rounded p-0.5 text-ink/50 transition hover:bg-ink/10 hover:text-ink"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        )}
      </div>
    </div>
  );
}
