// The VAT rates of the machine (adapter/vat.py): one table for every app of the
// box. The box uses it only to check the rate a document shows and to fill a
// missing net or gross amount; what the document itself says always wins. An
// empty table keeps the box reading VAT from the documents alone. The starting
// list is a suggestion the administrator checks before saving it.

import { useCallback, useEffect, useMemo, useState } from "react";
import { ListPlus, Percent, Plus, RefreshCw, X } from "lucide-react";

import {
  AdminError,
  readVatRates,
  saveVatRates,
  vatRatesProblem,
  type VatCategory,
  type VatRate,
  type VatRatesProblem,
  type VatRatesView,
  type VatRateTable,
} from "@/lib/auth/admin-client";
import { useLang } from "../i18n";
import { Button, Card, Notice, errorText, fill, formatTime } from "./ui";

type Row = {
  key: number;
  country: string;
  rate: string;
  category: VatCategory;
  valid_from: string;
  valid_to: string;
  note: string;
};

const FIELD =
  "rounded-lg border border-ink/15 bg-ink/5 px-2 py-1 text-xs text-ink outline-none focus:border-brand-soft";
const BAD = "border-rose-500/70";

const CATEGORY_TEXT: Record<VatCategory, string> = {
  standard: "Standard rate",
  reduced: "Reduced rate",
  zero: "Zero rate",
  exempt: "Exempt",
  reverse: "Reverse charge",
};

const PROBLEM_TEXT: Record<string, string> = {
  country: "The country is a two-letter ISO code (for example HU, DE, GB).",
  date: "A date is not valid.",
  rate: "The rate is between 0 and 100 % with at most two decimals. Only the zero rate, exempt and reverse charge categories are 0 %.",
  period: "The period ends before it starts.",
  note: "The note is one line of at most 200 characters.",
  overlap: "This rate overlaps another rate of the same country and category in the same period.",
  home: "The home country has no rate in the table.",
  too_many: "The table has too many rates.",
};

let nextKey = 1;

function rowOf(rate: VatRate): Row {
  return {
    key: nextKey++,
    country: rate.country,
    rate: String(rate.rate),
    category: rate.category,
    valid_from: rate.valid_from ?? "",
    valid_to: rate.valid_to ?? "",
    note: rate.note ?? "",
  };
}

function parsedRate(text: string): number | string {
  const value = Number(text.trim().replace(",", "."));
  return text.trim() !== "" && Number.isFinite(value) ? value : text;
}

/** What the box receives, in the order of the rows (a refusal names a row index). */
function tableOf(home: string, rows: Row[]): VatRateTable {
  return {
    home: home.trim().toUpperCase() || null,
    rates: rows.map((row) => ({
      country: row.country.trim().toUpperCase(),
      rate: parsedRate(row.rate) as number,
      category: row.category,
      valid_from: row.valid_from || null,
      valid_to: row.valid_to || null,
      note: row.note.trim() || null,
    })),
  };
}

const sameRate = (a: VatRate, b: VatRate) =>
  a.country === b.country &&
  a.category === b.category &&
  a.rate === b.rate &&
  (a.valid_from ?? "") === (b.valid_from ?? "");

/** The row index and the field a refusal points at (`rates[3].rate`). */
function problemAt(problem: VatRatesProblem | null): { row: number; field: string } | null {
  const match = problem?.field.match(/^rates\[(\d+)\](?:\.(\w+))?$/);
  return match ? { row: Number(match[1]), field: match[2] ?? "" } : null;
}

export function VatRatesTab() {
  const { tm, lang } = useLang();
  const [data, setData] = useState<VatRatesView | null>(null);
  const [home, setHome] = useState("");
  const [rows, setRows] = useState<Row[]>([]);
  const [busy, setBusy] = useState<"load" | "save" | null>(null);
  const [error, setError] = useState("");
  const [problem, setProblem] = useState<VatRatesProblem | null>(null);
  const [notice, setNotice] = useState("");

  const show = useCallback((fresh: VatRatesView) => {
    setData(fresh);
    setHome(fresh.table.home ?? "");
    setRows(fresh.table.rates.map(rowOf));
  }, []);

  const load = useCallback(async () => {
    setBusy("load");
    setError("");
    setProblem(null);
    try {
      show(await readVatRates());
    } catch (err) {
      setError(errorText(err, tm));
    } finally {
      setBusy(null);
    }
  }, [show, tm]);

  useEffect(() => {
    void load();
  }, [load]);

  const saved = useMemo(
    () => (data ? JSON.stringify(tableOf(data.table.home ?? "", data.table.rates.map(rowOf))) : ""),
    [data],
  );
  const table = tableOf(home, rows);
  const dirty = data !== null && JSON.stringify(table) !== saved;
  const at = problemAt(problem);
  const missing = (data?.suggestions ?? []).filter((s) => !table.rates.some((r) => sameRate(r, s)));

  const change = (key: number, patch: Partial<Row>) =>
    setRows((current) => current.map((row) => (row.key === key ? { ...row, ...patch } : row)));

  function addRow() {
    setRows((current) => [
      ...current,
      {
        key: nextKey++,
        country: home.trim().toUpperCase(),
        rate: "",
        category: "standard",
        valid_from: "",
        valid_to: "",
        note: "",
      },
    ]);
  }

  async function save() {
    if (!data) return;
    setBusy("save");
    setError("");
    setProblem(null);
    setNotice("");
    try {
      show(await saveVatRates(data.revision, table));
      setNotice(tm("Saved."));
    } catch (err) {
      setError(errorText(err, tm));
      setProblem(vatRatesProblem(err));
      if (err instanceof AdminError && err.code === "profile_changed") {
        try {
          show(await readVatRates());
        } catch {
          // the error above already tells the administrator to try again
        }
      }
    } finally {
      setBusy(null);
    }
  }

  const problemText = problem
    ? at
      ? fill(tm("Row {n}: {problem}"), {
          n: at.row + 1,
          problem: tm(PROBLEM_TEXT[problem.code] ?? "The entry is not valid."),
        })
      : tm(PROBLEM_TEXT[problem.code] ?? "The entry is not valid.")
    : "";
  const bad = (index: number, field: string) =>
    at && at.row === index && (at.field === field || at.field === "") ? BAD : "";
  const disabled = busy !== null;
  const maxNote = data?.limits.max_note ?? 200;

  return (
    <Card
      title={tm("VAT rates")}
      icon={<Percent className="h-4 w-4" />}
      actions={
        <Button busy={busy === "load"} onClick={() => void load()} disabled={disabled}>
          <RefreshCw className="h-3.5 w-3.5" />
          {tm("Refresh")}
        </Button>
      }
    >
      <p className="mb-3 text-xs text-ink/60">
        {tm(
          "One table for every app of this machine. The AI Box uses these rates only to check the rate a document shows and to fill in a missing net or gross amount. What the document itself says always wins.",
        )}
      </p>
      {data && !data.configured && (
        <Notice tone="warn">
          {tm(
            "No VAT rates are set: the AI Box reads VAT from the documents alone and does not check the rates.",
          )}
        </Notice>
      )}
      {error && <Notice tone="error">{error}</Notice>}
      {problemText && <Notice tone="error">{problemText}</Notice>}
      {notice && <Notice tone="ok">{notice}</Notice>}

      <fieldset disabled={disabled || !data} className="mt-3 space-y-3">
        <label className="flex flex-wrap items-center gap-2 text-xs">
          <span className="font-medium text-ink/70">{tm("Home country")}</span>
          <input
            value={home}
            maxLength={2}
            placeholder="HU"
            onChange={(e) => setHome(e.target.value.toUpperCase())}
            className={`${FIELD} w-14 uppercase ${problem?.field === "home" ? BAD : ""}`}
          />
          <span className="text-[11px] text-ink/50">
            {tm("Used when a document names no country.")}
          </span>
        </label>

        {rows.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-[11px] text-ink/55">
                  <th className="py-1 pr-2 font-medium">{tm("Country")}</th>
                  <th className="py-1 pr-2 font-medium">{tm("Rate (%)")}</th>
                  <th className="py-1 pr-2 font-medium">{tm("Category")}</th>
                  <th className="py-1 pr-2 font-medium">{tm("Valid from")}</th>
                  <th className="py-1 pr-2 font-medium">{tm("Valid until")}</th>
                  <th className="py-1 pr-2 font-medium">{tm("Note")}</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {rows.map((row, index) => (
                  <tr key={row.key} className="align-top">
                    <td className="py-1 pr-2">
                      <input
                        value={row.country}
                        maxLength={2}
                        aria-label={tm("Country")}
                        onChange={(e) => change(row.key, { country: e.target.value.toUpperCase() })}
                        className={`${FIELD} w-14 uppercase ${bad(index, "country")}`}
                      />
                    </td>
                    <td className="py-1 pr-2">
                      <input
                        value={row.rate}
                        inputMode="decimal"
                        aria-label={tm("Rate (%)")}
                        onChange={(e) => change(row.key, { rate: e.target.value })}
                        className={`${FIELD} w-20 ${bad(index, "rate")}`}
                      />
                    </td>
                    <td className="py-1 pr-2">
                      <select
                        value={row.category}
                        aria-label={tm("Category")}
                        onChange={(e) =>
                          change(row.key, { category: e.target.value as VatCategory })
                        }
                        className={`${FIELD} ${bad(index, "category")}`}
                      >
                        {(data?.categories ?? []).map((category) => (
                          <option key={category} value={category}>
                            {tm(CATEGORY_TEXT[category] ?? category)}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td className="py-1 pr-2">
                      <input
                        type="date"
                        value={row.valid_from}
                        aria-label={tm("Valid from")}
                        onChange={(e) => change(row.key, { valid_from: e.target.value })}
                        className={`${FIELD} ${bad(index, "valid_from")}`}
                      />
                    </td>
                    <td className="py-1 pr-2">
                      <input
                        type="date"
                        value={row.valid_to}
                        aria-label={tm("Valid until")}
                        onChange={(e) => change(row.key, { valid_to: e.target.value })}
                        className={`${FIELD} ${bad(index, "valid_to")}`}
                      />
                    </td>
                    <td className="py-1 pr-2">
                      <input
                        value={row.note}
                        maxLength={maxNote}
                        aria-label={tm("Note")}
                        onChange={(e) => change(row.key, { note: e.target.value })}
                        className={`${FIELD} w-full min-w-32 ${bad(index, "note")}`}
                      />
                    </td>
                    <td className="py-1">
                      <button
                        type="button"
                        aria-label={tm("Remove")}
                        onClick={() =>
                          setRows((current) => current.filter((r) => r.key !== row.key))
                        }
                        className="mt-1 text-ink/45 hover:text-ink"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <div className="flex flex-wrap items-center gap-2">
          <Button onClick={addRow} disabled={rows.length >= (data?.limits.max_rates ?? 500)}>
            <Plus className="h-3.5 w-3.5" />
            {tm("Add rate")}
          </Button>
          <Button
            disabled={missing.length === 0}
            onClick={() => setRows((current) => [...current, ...missing.map(rowOf)])}
          >
            <ListPlus className="h-3.5 w-3.5" />
            {tm("Add the suggested rates")}
          </Button>
          {data && (
            <span className="text-[11px] text-ink/50">
              {fill(
                tm(
                  "The suggested standard rates are as of {date}. Check them against the current law before saving.",
                ),
                { date: data.suggestions_as_of },
              )}
            </span>
          )}
        </div>
      </fieldset>

      <div className="mt-3 flex flex-wrap items-center justify-end gap-3">
        {data?.table.updated_by && data.table.updated_at ? (
          <span className="text-[11px] text-ink/50">
            {fill(tm("Last saved by {user}, {time}"), {
              user: data.table.updated_by,
              time: formatTime(data.table.updated_at, lang),
            })}
          </span>
        ) : null}
        <Button
          kind="primary"
          busy={busy === "save"}
          disabled={!dirty || disabled}
          onClick={() => void save()}
        >
          {tm("Save")}
        </Button>
      </div>
    </Card>
  );
}
