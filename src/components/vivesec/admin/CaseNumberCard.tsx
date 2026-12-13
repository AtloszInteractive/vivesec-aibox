// Case numbers on the administration page (adapter casenum.py): the mode of
// this app (off, optional, required) and the numbering the box issues numbers
// by: a template with tokens, a prefix, the first number and when the count
// starts again. The box checks every setting; this card shows its refusal at
// the field it names, and a live preview of the next number it would issue.

import { useCallback, useEffect, useRef, useState } from "react";
import { FileSearch, RefreshCw } from "lucide-react";

import { appLabel } from "@/lib/app-switch";
import {
  AdminError,
  caseNumberingProblem,
  previewCaseNumbering,
  readCaseNumbers,
  saveCaseNumbers,
  type CaseNumbering,
  type CaseNumbersView,
  type CaseRefMode,
  type CaseReset,
} from "@/lib/auth/admin-client";
import { useLang } from "../i18n";
import { Button, Card, Notice, SelectField, TextField, errorText, fill, type Tm } from "./ui";

type Form = {
  mode: CaseRefMode;
  template: string;
  prefix: string;
  start: string;
  reset: CaseReset;
};
type Problems = Partial<Record<"template" | "prefix" | "start" | "reset", string>>;
type Feedback = { tone: "ok" | "error"; text: string } | null;

const MODE_TEXT: Record<CaseRefMode, string> = {
  off: "Off: no case number is asked for",
  optional: "Optional: a case number may be given",
  required: "Required: a case number is asked for before every question and task",
};

const RESET_TEXT: Record<CaseReset, string> = {
  never: "Never",
  yearly: "Every year",
  monthly: "Every month",
};

const TOKEN_MEANING: Record<string, string> = {
  year4: "Year, 4 digits",
  year2: "Year, 2 digits",
  month2: "Month, 2 digits",
  sequence: "Sequence number",
  sequence_padded: "Sequence number, padded with zeros to n digits (1 to 12)",
  prefix: "The prefix set here",
};

const PROBLEM_TEXT: Record<string, string> = {
  template_type: "The template must be text.",
  template_empty: "The template is empty.",
  template_too_long:
    "The template, or a number made from it, is too long (at most {max} characters).",
  template_control: "The template has control characters.",
  template_brace: "A curly bracket in the template is not part of a token or is not closed.",
  template_token:
    "The template has an unknown token, or a width on a token that takes none. See the tokens below.",
  template_width: "The width of the sequence number is 1 to {max} digits.",
  template_sequence: "The template needs exactly one sequence token, for example {SORSZÁM:4}.",
  prefix_type: "The prefix must be text.",
  prefix_too_long: "The prefix is too long (at most {max} characters).",
  prefix_chars: "The prefix takes no spaces, curly brackets or control characters.",
  prefix_required: "The template uses the prefix token, so a prefix is needed.",
  start_type: "The first number must be a whole number.",
  start_range: "The first number is out of range (0 to {max}).",
  reset_unknown: "Choose when the count starts again.",
  reset_needs_year: "Starting again every year needs the year in the template.",
  reset_needs_month: "Starting again every month needs the year and the month in the template.",
};

const FIELD_OF: Record<string, keyof Problems> = {
  template: "template",
  numbering: "template",
  prefix: "prefix",
  start: "start",
  reset: "reset",
};

function formOf(view: CaseNumbersView): Form {
  const numbering = view.numbering;
  return {
    mode: view.mode ?? view.effective_mode,
    template: numbering?.template ?? "",
    prefix: numbering?.prefix ?? "",
    start: String(numbering?.start ?? 1),
    reset: numbering?.reset ?? "never",
  };
}

function numberingOf(form: Form): CaseNumbering | null {
  if (!form.template.trim()) return null;
  return {
    template: form.template,
    prefix: form.prefix,
    start: /^\d+$/.test(form.start.trim()) ? Number(form.start.trim()) : Number.NaN,
    reset: form.reset,
  };
}

/** The refusal of one field, in the screen language. */
function problemText(view: CaseNumbersView, code: string, tm: Tm): string {
  const known = PROBLEM_TEXT[code];
  if (!known) return tm("The box does not accept this value.");
  const max = code.startsWith("prefix")
    ? view.limits.max_prefix
    : code === "template_width"
      ? view.limits.max_width
      : code === "start_range"
        ? view.limits.max_start
        : view.limits.max_case_ref;
  return fill(tm(known), { max });
}

export function CaseNumberCard({ onSaved }: { onSaved: () => void }) {
  const { tm } = useLang();
  const [view, setView] = useState<CaseNumbersView | null>(null);
  const [form, setForm] = useState<Form | null>(null);
  const [loadError, setLoadError] = useState("");
  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState<Feedback>(null);
  const [problems, setProblems] = useState<Problems>({});
  const [preview, setPreview] = useState<{ next: string | null; error: string | null } | null>(
    null,
  );
  const previewSeq = useRef(0);

  const load = useCallback(async () => {
    try {
      const next = await readCaseNumbers();
      setView(next);
      setForm(formOf(next));
      setLoadError("");
    } catch (err) {
      setLoadError(errorText(err, tm));
    }
  }, [tm]);
  useEffect(() => {
    void load();
  }, [load]);

  // The live preview: the box renders the next number from the template as it is typed.
  const numbering = form ? numberingOf(form) : null;
  const numberingKey = numbering ? JSON.stringify(numbering) : "";
  useEffect(() => {
    if (!view || !numbering) {
      setPreview(null);
      setProblems({});
      return;
    }
    if (Number.isNaN(numbering.start)) {
      setProblems({ start: tm(PROBLEM_TEXT.start_type) });
      setPreview(null);
      return;
    }
    const seq = ++previewSeq.current;
    const timer = window.setTimeout(() => {
      previewCaseNumbering(numbering)
        .then((res) => {
          if (seq !== previewSeq.current) return;
          setProblems({});
          setPreview({ next: res.next, error: res.next_error });
        })
        .catch((err: unknown) => {
          if (seq !== previewSeq.current) return;
          setPreview(null);
          const problem = caseNumberingProblem(err);
          if (problem) {
            setProblems({
              [FIELD_OF[problem.field] ?? "template"]: problemText(view, problem.code, tm),
            });
          } else {
            setProblems({});
          }
        });
    }, 350);
    return () => window.clearTimeout(timer);
    // numberingKey stands for the numbering object.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [view, numberingKey, tm]);

  if (!view || !form) {
    return (
      <Card title={tm("Case numbers, questions and tasks")} icon={<FileSearch className="h-4 w-4" />}>
        {loadError && <Notice tone="error">{loadError}</Notice>}
        {!loadError && <p className="text-xs text-ink/55">{tm("Loading…")}</p>}
      </Card>
    );
  }

  const set = (patch: Partial<Form>) => {
    setForm({ ...form, ...patch });
    setFeedback(null);
  };
  const saved = formOf(view);
  const dirty = (Object.keys(saved) as (keyof Form)[]).some((key) => saved[key] !== form[key]);
  const blocked = Object.values(problems).some(Boolean);
  const usesPrefix = /\{(ELŐTAG|ELOTAG|PREFIX)\}/i.test(form.template);
  const resetsNeedDate = form.reset !== "never";

  const save = async () => {
    setSaving(true);
    setFeedback(null);
    try {
      const res = await saveCaseNumbers(view.revision, {
        mode: form.mode,
        numbering: numberingOf(form),
      });
      setView(res);
      setForm(formOf(res));
      setProblems({});
      setFeedback({ tone: "ok", text: tm("The case number settings were saved.") });
      onSaved();
    } catch (err) {
      const problem = caseNumberingProblem(err);
      if (problem) {
        setProblems({
          [FIELD_OF[problem.field] ?? "template"]: problemText(view, problem.code, tm),
        });
      } else {
        setFeedback({ tone: "error", text: errorText(err, tm) });
        if (err instanceof AdminError && err.code === "profile_changed") void load();
      }
    } finally {
      setSaving(false);
    }
  };

  return (
    <Card
      title={tm("Case numbers, questions and tasks")}
      icon={<FileSearch className="h-4 w-4" />}
      actions={
        <Button onClick={() => void load()} disabled={saving}>
          <RefreshCw className="h-3.5 w-3.5" />
          {tm("Refresh")}
        </Button>
      }
    >
      <p className="mb-3 text-xs text-ink/65">
        {fill(
          tm(
            "Case numbers of the {app}: whether users give one before a question or task, and how the box numbers new cases. The settings apply to this app only.",
          ),
          { app: appLabel(view.app, {}) },
        )}
      </p>
      {feedback && (
        <div className="mb-3">
          <Notice tone={feedback.tone}>{feedback.text}</Notice>
        </div>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="sm:col-span-2">
          <SelectField
            label={tm("Case number mode")}
            value={form.mode}
            options={view.modes.map((value) => ({ value, label: tm(MODE_TEXT[value]) }))}
            onChange={(value) => set({ mode: value as CaseRefMode })}
          />
        </div>
        {view.mode === null && (
          <p className="text-[11px] text-ink/50 sm:col-span-2">
            {tm(
              "No mode was chosen here yet: the box configuration decides. Saving fixes the mode shown.",
            )}
          </p>
        )}
        <div className="sm:col-span-2">
          <TextField
            label={tm("Template")}
            value={form.template}
            onChange={(e) => set({ template: e.target.value })}
            maxLength={view.limits.max_template}
            placeholder="BV-{ÉÉÉÉ}-{SORSZÁM:4}"
            error={problems.template}
            hint={tm(
              "Text and tokens, with any separator between them. Leave it empty for free-form case numbers.",
            )}
          />
        </div>
        <TextField
          label={tm("Prefix")}
          value={form.prefix}
          onChange={(e) => set({ prefix: e.target.value })}
          maxLength={view.limits.max_prefix}
          placeholder="BV"
          error={problems.prefix}
          hint={usesPrefix ? tm("Used for the prefix token of the template.") : undefined}
        />
        <TextField
          label={tm("First number")}
          value={form.start}
          inputMode="numeric"
          onChange={(e) => set({ start: e.target.value })}
          error={problems.start}
          hint={tm("The first sequence number of a period. Raising it moves the count forward.")}
        />
        <div className="sm:col-span-2">
          <SelectField
            label={tm("The count starts again")}
            value={form.reset}
            options={view.resets.map((value) => ({ value, label: tm(RESET_TEXT[value]) }))}
            onChange={(value) => set({ reset: value as CaseReset })}
          />
          {problems.reset ? (
            <span role="alert" className="mt-1 block text-[11px] text-rose-700 dark:text-rose-300">
              {problems.reset}
            </span>
          ) : (
            resetsNeedDate && (
              <span className="mt-1 block text-[11px] text-ink/45">
                {tm(
                  "Starting again needs the year (and for every month, the month) in the template.",
                )}
              </span>
            )
          )}
        </div>
      </div>

      {numbering && (
        <div className="mt-3 rounded-lg border border-ink/10 bg-ink/[0.03] px-3 py-2 text-xs">
          <span className="text-ink/60">{tm("Next case number")}: </span>
          {preview?.next ? (
            <span className="font-mono font-semibold text-ink">{preview.next}</span>
          ) : (
            <span className="text-ink/45">—</span>
          )}
          {preview?.error && (
            <p className="mt-1 text-[11px] text-amber-800 dark:text-amber-200">
              {tm("The next number cannot be worked out now.")}
            </p>
          )}
        </div>
      )}
      {!numbering && (
        <p className="mt-3 text-xs text-ink/55">
          {view.pattern
            ? tm("Without a template, case numbers must have the form the box configuration sets.")
            : tm("Without a template, a case number is free text and the box issues none.")}
        </p>
      )}
      {!view.numbering_valid && view.numbering && (
        <div className="mt-3">
          <Notice tone="warn">
            {tm("The saved numbering is not valid any more, so the box issues no numbers.")}
          </Notice>
        </div>
      )}

      <details className="mt-3 text-xs text-ink/70">
        <summary className="cursor-pointer text-ink/80">{tm("Tokens for the template")}</summary>
        <ul className="mt-2 space-y-1">
          {view.tokens.map((token) => (
            <li key={token.token} className="flex flex-wrap gap-x-2">
              <code className="rounded bg-ink/10 px-1">{token.token}</code>
              <span>{tm(TOKEN_MEANING[token.meaning] ?? token.meaning)}</span>
              <span className="text-ink/45">
                {tm("e.g.")} {token.example}
              </span>
              <span className="text-ink/40">({token.aliases.join(", ")})</span>
            </li>
          ))}
        </ul>
        <p className="mt-2 text-ink/55">
          {tm(
            "Changing the settings never rewrites a number already issued. A new template or prefix starts a new count.",
          )}
        </p>
      </details>

      <div className="mt-4 flex justify-end gap-2">
        <Button
          disabled={!dirty || saving}
          onClick={() => {
            setForm(formOf(view));
            setProblems({});
            setFeedback(null);
          }}
        >
          {tm("Discard changes")}
        </Button>
        <Button
          kind="primary"
          busy={saving}
          disabled={!dirty || blocked}
          onClick={() => void save()}
        >
          {tm("Save")}
        </Button>
      </div>
    </Card>
  );
}
