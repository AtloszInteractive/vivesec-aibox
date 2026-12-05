import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { Building2 } from "lucide-react";

import { readCompanyLogo, readCompanyView, type CompanyView } from "@/lib/api/rag.functions";
import { ACCENT_TEXT } from "./brand";
import { useLang } from "./i18n";

/** The settings menu's entry for the company details (R-A2). */
export function CompanyInfoMenuItem({ onOpen }: { onOpen: () => void }) {
  const { tm } = useLang();
  return (
    <button
      type="button"
      onClick={onOpen}
      className="flex w-full items-center gap-2 px-3 py-2.5 text-left text-[13px] text-ink/80 transition hover:bg-ink/5 hover:text-brand-soft"
    >
      <Building2 className="h-3.5 w-3.5 shrink-0" style={{ color: ACCENT_TEXT }} />
      <span className="flex-1 truncate">{tm("Company details")}</span>
    </button>
  );
}

/**
 * The company profile as this user may read it (R-A2): the facts in effect, up
 * to the user's clearance (the box filters them), and the logo the box puts in
 * the files it writes. Read-only: the administrator keeps the profile.
 */
export function CompanyInfoDialog({ onClose }: { onClose: () => void }) {
  const { tm } = useLang();
  const [view, setView] = useState<CompanyView | null>(null);
  const [logo, setLogo] = useState<string | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    let cancelled = false;
    readCompanyView()
      .then((next) => {
        if (cancelled) return;
        setView(next);
        if (next.logo) {
          void readCompanyLogo()
            .then((url) => {
              if (!cancelled) setLogo(url);
            })
            .catch(() => undefined);
        }
      })
      .catch(() => {
        if (!cancelled) setError(true);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const groups = (view?.schema ?? [])
    .map((group) => ({
      group,
      facts: (view?.facts ?? []).filter((f) => f.group === group.id),
    }))
    .filter((g) => g.facts.length);

  return createPortal(
    <div
      className="fixed inset-0 z-[100] grid place-items-center overflow-y-auto bg-black/60 p-4 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-labelledby="company-info-title"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
      onKeyDown={(e) => {
        if (e.key === "Escape") onClose();
      }}
    >
      <div
        className="flex max-h-[calc(100dvh-2rem)] w-full max-w-lg flex-col rounded-2xl border border-ink/10 p-4 shadow-2xl shadow-shade/60"
        style={{ backgroundColor: "var(--surface-1)" }}
      >
        <div
          id="company-info-title"
          className="mb-1 flex items-center gap-2 text-[13px] font-semibold text-ink"
        >
          <Building2 className="h-4 w-4" style={{ color: ACCENT_TEXT }} />
          {tm("Company details")}
        </div>
        <p className="mb-3 text-[12px] text-ink/60">
          {tm(
            "What the administrator recorded about your organisation and you may see. The assistant uses it as background, and the files it writes carry the logo.",
          )}
        </p>

        <div className="min-h-0 flex-1 overflow-y-auto pr-1">
          {error ? (
            <p className="text-[13px] text-rose-700 dark:text-rose-300">
              {tm("The company details could not be loaded.")}
            </p>
          ) : !view ? (
            <p className="text-[13px] text-ink/60">{tm("Loading…")}</p>
          ) : (
            <>
              {view.logo && (
                <div className="mb-3 grid h-16 place-items-center rounded-lg border border-ink/10 bg-white px-3">
                  {logo ? (
                    <img
                      src={logo}
                      alt={tm("Logo")}
                      className="max-h-12 max-w-full object-contain"
                    />
                  ) : null}
                </div>
              )}
              {groups.length === 0 ? (
                <p className="text-[13px] text-ink/60">
                  {tm("No company details have been recorded yet.")}
                </p>
              ) : (
                groups.map(({ group, facts }) => (
                  <section key={group.id} className="mb-3">
                    <h3 className="mb-1 text-[11px] uppercase tracking-wider text-ink/55">
                      {tm(group.label)}
                    </h3>
                    <dl className="space-y-1">
                      {facts.map((fact, index) => {
                        const field = group.fields.find((f) => f.id === fact.field);
                        const name = field ? tm(field.label) : fact.field;
                        return (
                          <div
                            key={`${fact.field}-${index}`}
                            className="grid grid-cols-[minmax(0,2fr)_minmax(0,3fr)] gap-2 text-[12.5px]"
                          >
                            <dt className="text-ink/60">
                              {fact.label ? `${name}: ${fact.label}` : name}
                            </dt>
                            <dd className="whitespace-pre-wrap break-words text-ink">
                              {fact.value}
                            </dd>
                          </div>
                        );
                      })}
                    </dl>
                  </section>
                ))
              )}
              {view.editable && (
                <p className="mt-2 text-[12px] text-ink/60">
                  {tm(
                    "You can change the company details and the logo in the administration, under Company profile.",
                  )}
                </p>
              )}
            </>
          )}
        </div>

        <div className="mt-3 flex justify-end">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-ink/10 px-3 py-1.5 text-xs text-ink/70 transition hover:bg-ink/5"
          >
            {tm("Close")}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
