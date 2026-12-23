// The case a question or task belongs to, chosen when a conversation or task
// starts (a box with case numbering, adapter casenum.py): a new case, whose next
// number the box offers (it issues the number with the first send), or an
// earlier case, picked from a searchable list or typed and checked by the box.
// The legal basis field stays where the box asks for it.

import { useEffect, useState } from "react";
import { Scale } from "lucide-react";

import {
  adapterCaseList,
  adapterCaseNext,
  adapterCaseValidate,
  purposeIncomplete,
  type AdapterCase,
  type AdapterCaseNext,
  type AdapterCaseValidation,
  type AdapterPurposeConfig,
  type RequestPurpose,
} from "@/lib/rag/adapter-client";
import { ACCENT, ACCENT_TEXT, ON_ACCENT } from "./brand";
import { formatDateTime } from "./date-format";
import { useLang } from "./i18n";

type Choice = "new" | "existing";

const VALIDATION_TEXT: Record<string, string> = {
  case_ref_empty: "Enter or choose a case number.",
  case_ref_too_long: "The case number is too long.",
  case_ref_control: "The case number has characters that are not allowed.",
  case_ref_format: "The case reference does not have the expected form.",
};

const INPUT =
  "w-full rounded-lg border bg-shade/30 px-3 py-2 text-[13px] text-ink outline-none placeholder:text-ink/35 focus:border-ink/30";

export function CaseDialog({
  config,
  value,
  onCancel,
  onSave,
}: {
  config: AdapterPurposeConfig;
  value: RequestPurpose;
  onCancel: () => void;
  onSave: (value: RequestPurpose) => void;
}) {
  const { tm, lang } = useLang();
  const askBasis = config.fields.includes("legal_basis");
  const [choice, setChoice] = useState<Choice>(
    value.caseMode === "existing" && value.caseRef ? "existing" : "new",
  );
  const [legalBasis, setLegalBasis] = useState(value.legalBasis ?? "");

  // New case: the number the box would issue now (not taken).
  const [offer, setOffer] = useState<AdapterCaseNext | null>(null);
  const [offerFailed, setOfferFailed] = useState(false);
  useEffect(() => {
    if (choice !== "new") return;
    let live = true;
    setOffer(null);
    setOfferFailed(false);
    adapterCaseNext()
      .then((res) => live && setOffer(res))
      .catch(() => live && setOfferFailed(true));
    return () => {
      live = false;
    };
  }, [choice]);

  // Existing case: the list narrows with what is typed, and the typed number is
  // checked by the box against the template.
  const [typed, setTyped] = useState(choice === "existing" ? (value.caseRef ?? "") : "");
  const [cases, setCases] = useState<AdapterCase[] | null>(null);
  const [listFailed, setListFailed] = useState(false);
  const [checked, setChecked] = useState<{ for: string; result: AdapterCaseValidation } | null>(
    null,
  );
  const [checkFailed, setCheckFailed] = useState(false);
  const needle = typed.trim();
  useEffect(() => {
    if (choice !== "existing") return;
    let live = true;
    const timer = window.setTimeout(() => {
      adapterCaseList({ q: needle, limit: 50 })
        .then((res) => {
          if (!live) return;
          setCases(res.cases);
          setListFailed(false);
        })
        .catch(() => live && setListFailed(true));
    }, 250);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [choice, needle]);
  useEffect(() => {
    if (choice !== "existing" || !needle) return;
    let live = true;
    const timer = window.setTimeout(() => {
      adapterCaseValidate(needle)
        .then((result) => {
          if (!live) return;
          setChecked({ for: needle, result });
          setCheckFailed(false);
        })
        .catch(() => live && setCheckFailed(true));
    }, 350);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [choice, needle]);

  const result = checked && checked.for === needle ? checked.result : null;
  const existingRef = result?.valid ? result.case_ref : "";
  const draft: RequestPurpose =
    choice === "new"
      ? { caseMode: "new", caseRef: "", legalBasis }
      : { caseMode: "existing", caseRef: existingRef, legalBasis };
  const incomplete = purposeIncomplete(config, draft);
  const canSave = !incomplete && (choice === "new" || Boolean(existingRef));
  const withoutCase: RequestPurpose = { caseRef: "", legalBasis };
  const canSkip = !purposeIncomplete(config, withoutCase);

  const save = () => {
    if (canSave) onSave({ ...draft, legalBasis: askBasis ? legalBasis.trim() : "" });
  };

  const problem =
    choice === "existing" && needle
      ? checkFailed && !result
        ? tm("The case number could not be checked.")
        : result && !result.valid
          ? tm(VALIDATION_TEXT[result.code ?? ""] ?? VALIDATION_TEXT.case_ref_format)
          : null
      : null;
  const expected =
    result && !result.valid && result.code === "case_ref_format" && result.example
      ? tm("Expected form, e.g. {example}").replace("{example}", result.example)
      : null;

  const radio = (key: Choice, label: string, hint: string) => (
    <label
      className={`flex cursor-pointer items-start gap-2 rounded-lg border px-3 py-2 text-[12px] transition ${
        choice === key ? "border-ink/40 bg-ink/[0.06]" : "border-ink/10 hover:bg-ink/5"
      }`}
    >
      <input
        type="radio"
        name="case-choice"
        checked={choice === key}
        onChange={() => setChoice(key)}
        className="mt-0.5 accent-[#8C49E9]"
      />
      <span>
        <span className="block font-medium text-ink">{label}</span>
        <span className="block text-[11px] text-ink/55">{hint}</span>
      </span>
    </label>
  );

  return (
    <div
      className="fixed inset-0 z-[220] grid place-items-center bg-black/60 p-4 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onCancel();
      }}
    >
      <div
        className="max-h-[90vh] w-full max-w-md overflow-y-auto rounded-2xl border border-ink/10 p-4 shadow-2xl shadow-shade/60"
        style={{ backgroundColor: "var(--surface-1)" }}
        onKeyDown={(e) => {
          if (e.key === "Escape") onCancel();
        }}
      >
        <div className="mb-1 flex items-center gap-2 text-[13px] font-semibold">
          <Scale className="h-4 w-4" style={{ color: ACCENT_TEXT }} />
          {tm("Case number")}
        </div>
        <p className="mb-3 text-[12px] text-ink/60">
          {tm(
            config.mode === "required"
              ? "Choose the case this conversation or task belongs to. It is logged with every question."
              : "You may choose the case this conversation or task belongs to. It is logged with every question.",
          )}
        </p>

        <div className="mb-3 space-y-2">
          {radio("new", tm("New case"), tm("The box gives the next case number."))}
          {radio(
            "existing",
            tm("Continue an existing case"),
            tm("Pick an earlier case number or type one."),
          )}
        </div>

        {choice === "new" && (
          <div className="mb-3 min-h-10 rounded-lg border border-ink/10 bg-ink/[0.03] px-3 py-2 text-[12px]">
            {offer?.next ? (
              <span className="font-medium text-ink">
                {tm("Next case number: {number}").replace("{number}", offer.next)}
              </span>
            ) : offerFailed || offer?.next_error || (offer && !offer.next) ? (
              <span className="text-amber-800 dark:text-amber-200">
                {tm("The next case number cannot be shown now. The box issues it when you send.")}
              </span>
            ) : (
              <span className="text-ink/45">…</span>
            )}
            <div className="mt-1 text-[11px] text-ink/50">
              {tm("The number is taken when you send the first question or task, not now.")}
            </div>
          </div>
        )}

        {choice === "existing" && (
          <div className="mb-3">
            <input
              autoFocus
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
              maxLength={64}
              placeholder={tm("Search or type a case number")}
              aria-label={tm("Case number")}
              aria-invalid={problem ? true : undefined}
              className={`${INPUT} ${problem ? "border-rose-400/60" : "border-ink/15"}`}
            />
            <div className="mb-2 mt-1 min-h-4 space-y-0.5 text-[11px]">
              {problem && <div className="text-rose-700 dark:text-rose-300">{problem}</div>}
              {expected && <div className="text-rose-700 dark:text-rose-300">{expected}</div>}
              {result?.valid && !result.known && (
                <div className="text-ink/50">
                  {tm("This number is not in the list yet. It is added when you use it.")}
                </div>
              )}
            </div>
            <div className="max-h-44 overflow-y-auto rounded-lg border border-ink/10">
              {listFailed ? (
                <div className="px-3 py-2 text-[11.5px] text-ink/50">
                  {tm("The earlier case numbers could not be loaded.")}
                </div>
              ) : cases === null ? (
                <div className="px-3 py-2 text-[11.5px] text-ink/40">…</div>
              ) : cases.length === 0 ? (
                <div className="px-3 py-2 text-[11.5px] text-ink/50">
                  {tm("No earlier case number matches.")}
                </div>
              ) : (
                <ul className="divide-y divide-ink/5">
                  {cases.map((item) => (
                    <li key={item.case_ref}>
                      <button
                        type="button"
                        onClick={() => setTyped(item.case_ref)}
                        className={`flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left text-[12px] transition hover:bg-ink/5 ${
                          item.case_ref === needle ? "bg-ink/[0.06]" : ""
                        }`}
                      >
                        <span className="truncate font-medium text-ink">{item.case_ref}</span>
                        {item.last_ts ? (
                          <span className="shrink-0 text-[10.5px] text-ink/45">
                            {formatDateTime(item.last_ts * 1000, lang)}
                          </span>
                        ) : null}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        )}

        {askBasis && (
          <label className="mb-1 block text-[11px] uppercase tracking-wider text-ink/45">
            {tm("Legal basis")}
          </label>
        )}
        {!askBasis ? null : config.legalBases.length ? (
          <select
            value={legalBasis}
            onChange={(e) => setLegalBasis(e.target.value)}
            className="mb-4 w-full rounded-lg border border-ink/15 bg-shade/30 px-3 py-2 text-[13px] text-ink outline-none focus:border-ink/30"
          >
            <option value="">—</option>
            {config.legalBases.map((basis) => (
              <option key={basis} value={basis}>
                {basis}
              </option>
            ))}
          </select>
        ) : (
          <input
            value={legalBasis}
            onChange={(e) => setLegalBasis(e.target.value)}
            maxLength={200}
            className="mb-4 w-full rounded-lg border border-ink/15 bg-shade/30 px-3 py-2 text-[13px] text-ink outline-none focus:border-ink/30"
          />
        )}

        <div className="flex flex-wrap justify-end gap-2">
          <button
            onClick={onCancel}
            className="rounded-lg border border-ink/10 px-3 py-1.5 text-xs text-ink/70 transition hover:bg-ink/5"
          >
            {tm("Cancel")}
          </button>
          {canSkip && (
            <button
              onClick={() =>
                onSave({ ...withoutCase, legalBasis: askBasis ? legalBasis.trim() : "" })
              }
              className="rounded-lg border border-ink/10 px-3 py-1.5 text-xs text-ink/70 transition hover:bg-ink/5"
            >
              {tm("Continue without a case number")}
            </button>
          )}
          <button
            onClick={save}
            disabled={!canSave}
            className="rounded-lg px-3 py-1.5 text-xs font-medium disabled:opacity-50"
            style={{ backgroundColor: ACCENT, color: ON_ACCENT }}
          >
            {tm("Save")}
          </button>
        </div>
      </div>
    </div>
  );
}
