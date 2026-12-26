import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Check, ChevronDown, LayoutGrid } from "lucide-react";

import {
  appLabel,
  currentApp,
  loadAppSwitch,
  openViveflowTab,
  switchApp,
  viaTunnel,
} from "@/lib/app-switch";
import { VIVEFLOW_APP, type AppSwitch } from "@/lib/auth/protocol";
import { ACCENT_TEXT } from "./brand";
import { useLang } from "./i18n";
import { ViveflowFrame } from "./ViveflowFrame";

/**
 * The other apps of this box (P4): the Matrix AI and the Office AI next to it.
 * Shown only when the signed-in user may use more than one, through the
 * ViVeSecBox tunnel or behind the box's web front. A switch reloads the page.
 * ViveFlow is another program: it opens in a browser tab of its own, on a
 * ViVeSecBox tile in a frame over this page.
 */
export function AppSwitcher() {
  const { tm } = useLang();
  const [found, setFound] = useState<AppSwitch | null>(null);
  const [open, setOpen] = useState(false);
  const [leaving, setLeaving] = useState<string | null>(null);
  const [viveflow, setViveflow] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const current = currentApp();

  useEffect(() => {
    let cancelled = false;
    void loadAppSwitch()
      .then((result) => {
        if (!cancelled) setFound(result);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, [open]);

  if (!found) return null;
  const name = (app: string) => appLabel(app, found.labels);

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        aria-haspopup="menu"
        title={tm("Switch app")}
        disabled={leaving !== null}
        className="inline-flex max-w-[12rem] items-center gap-1.5 rounded-full border border-ink/10 bg-ink/5 px-2.5 py-1.5 text-xs text-ink/85 transition hover:bg-ink/10 disabled:opacity-60"
      >
        <LayoutGrid className="h-3.5 w-3.5 shrink-0" style={{ color: ACCENT_TEXT }} />
        <span className="hidden truncate sm:inline">
          {leaving ? tm("Opening {app}…").replace("{app}", name(leaving)) : name(current)}
        </span>
        <ChevronDown
          className={`h-3.5 w-3.5 shrink-0 text-ink/50 transition-transform ${open ? "rotate-180" : ""}`}
        />
      </button>
      {open && (
        <div
          role="menu"
          aria-label={tm("Switch app")}
          className="absolute right-0 z-50 mt-2 w-56 overflow-hidden rounded-xl border border-ink/10 bg-surface-3 py-1 shadow-2xl shadow-shade/60"
        >
          {found.apps.map((app) => (
            <button
              key={app}
              role="menuitemradio"
              aria-checked={app === current}
              type="button"
              onClick={() => {
                setOpen(false);
                if (app === current) return;
                if (app === VIVEFLOW_APP) {
                  if (viaTunnel()) setViveflow(true);
                  else openViveflowTab();
                  return;
                }
                setLeaving(app);
                switchApp(app);
              }}
              className="flex w-full items-center gap-2 px-3 py-2.5 text-left text-[13px] text-ink/80 transition hover:bg-ink/5 hover:text-brand-soft"
            >
              <span className="truncate">{name(app)}</span>
              {app === current && (
                <Check className="ml-auto h-3.5 w-3.5 shrink-0" style={{ color: ACCENT_TEXT }} />
              )}
            </button>
          ))}
        </div>
      )}
      {viveflow &&
        createPortal(
          <ViveflowFrame back={name(current)} onClose={() => setViveflow(false)} />,
          document.body,
        )}
    </div>
  );
}
