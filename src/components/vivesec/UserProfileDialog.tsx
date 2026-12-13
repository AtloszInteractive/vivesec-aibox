import { useCallback, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { UserRound } from "lucide-react";

import {
  getMyProfile,
  saveMyProfile,
  snoozeProfileReminder,
  type UserProfile,
  type UserProfileState,
} from "@/lib/api/rag.functions";
import { AdapterError } from "@/lib/rag/adapter-client";
import { appKey } from "@/lib/app-switch";
import { ACCENT, ACCENT_TEXT, ON_ACCENT } from "./brand";
import { LANGS, useLang } from "./i18n";

// The limits of adapter/user_profile.py (the box checks them again).
const LIMITS = { name: 100, role: 150, unit: 150, responsibilities: 600 } as const;
const MAX_TASKS = 8;
const MAX_TASK = 150;

const FIELD_LABELS: Record<string, string> = {
  name: "Name",
  role: "Role",
  unit: "Organisational unit",
  responsibilities: "Responsibilities",
  tasks: "Frequent tasks",
  style: "Answer style",
  address: "Form of address",
  language: "Base language",
};

const EMPTY: UserProfile = {
  name: "",
  role: "",
  unit: "",
  responsibilities: "",
  tasks: [],
  style: "",
  address: "",
  language: "",
  language_always: false,
};

const inputClass =
  "w-full rounded-lg border border-ink/15 bg-shade/30 px-3 py-2 text-[13px] text-ink outline-none focus:border-ink/30";
const labelClass = "mb-1 block text-[11px] uppercase tracking-wider text-ink/55";

/**
 * The reminder to fill in the profile (test 48-11, AH11): once the app is
 * loaded, a non-blocking notice while the box says the user's profile is
 * empty. "Later" is kept by the box for this user (a few days, whatever the
 * browser or the frame reload does; the box's `snoozed`). Only when the box
 * cannot be told, it falls back to the browser session. A failed lookup shows
 * nothing.
 */
export function UserProfileNudge() {
  const { tm } = useLang();
  const [key, setKey] = useState<string | null>(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    let live = true;
    getMyProfile()
      .then((state) => {
        if (!live || state.filled !== false || state.snoozed || !state.owner) return;
        const stored = `${appKey("vivesec.profile-nudge")}:${state.owner}`;
        try {
          if (sessionStorage.getItem(stored)) return;
        } catch {
          // No session storage: ask again on the next load.
        }
        setKey(stored);
      })
      .catch(() => {});
    return () => {
      live = false;
    };
  }, []);

  function later() {
    snoozeProfileReminder().catch(() => {
      try {
        if (key) sessionStorage.setItem(key, "1");
      } catch {
        // The notice just comes back on the next load.
      }
    });
    setKey(null);
  }

  return (
    <>
      {key && !open && (
        <div
          role="status"
          data-testid="profile-nudge"
          className="fixed bottom-4 right-4 z-[90] w-[min(24rem,calc(100vw-2rem))] rounded-2xl border border-ink/10 p-4 shadow-2xl shadow-shade/60"
          style={{ backgroundColor: "var(--surface-1)" }}
        >
          <div className="flex items-start gap-2 text-[13px] text-ink">
            <UserRound className="mt-0.5 h-4 w-4 shrink-0" style={{ color: ACCENT_TEXT }} />
            <p>{tm("Fill in your personal profile for a personalised result.")}</p>
          </div>
          <div className="mt-3 flex justify-end gap-2">
            <button
              type="button"
              onClick={later}
              className="rounded-lg border border-ink/10 px-3 py-1.5 text-xs text-ink/70 transition hover:bg-ink/5"
            >
              {tm("Later")}
            </button>
            <button
              type="button"
              onClick={() => setOpen(true)}
              className="rounded-lg px-3 py-1.5 text-xs font-medium"
              style={{ backgroundColor: ACCENT, color: ON_ACCENT }}
            >
              {tm("Fill in now")}
            </button>
          </div>
        </div>
      )}
      {open && (
        <UserProfileDialog
          onClose={() => {
            setOpen(false);
            setKey(null);
          }}
        />
      )}
    </>
  );
}

/** The settings menu's entry for the user's own profile (F1). */
export function UserProfileMenuItems({ onOpen }: { onOpen: () => void }) {
  const { tm } = useLang();
  return (
    <>
      <div className="mt-1 border-t border-ink/5 px-3 pb-1 pt-2.5 text-[10.5px] uppercase tracking-wider text-ink/55">
        {tm("My profile")}
      </div>
      <button
        type="button"
        onClick={onOpen}
        className="flex w-full items-center gap-2 px-3 py-2.5 text-left text-[13px] text-ink/80 transition hover:bg-ink/5 hover:text-brand-soft"
      >
        <UserRound className="h-3.5 w-3.5 shrink-0" style={{ color: ACCENT_TEXT }} />
        <span className="flex-1 truncate">{tm("Edit my profile")}</span>
      </button>
    </>
  );
}

/**
 * The user's own profile (F1), edited by the user in the settings menu: who
 * they are and how they like answers. The assistant gets it as background
 * only; the box keeps it per user and never shows it to anybody else.
 */
export function UserProfileDialog({ onClose }: { onClose: () => void }) {
  const { tm } = useLang();
  const [state, setState] = useState<UserProfileState | null>(null);
  const [draft, setDraft] = useState<UserProfile>(EMPTY);
  const [tasksText, setTasksText] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ kind: "ok" | "error"; text: string } | null>(null);

  const take = useCallback((next: UserProfileState) => {
    setState(next);
    setDraft({ ...EMPTY, ...next.profile });
    setTasksText((next.profile.tasks ?? []).join("\n"));
  }, []);

  const load = useCallback(async () => {
    try {
      take(await getMyProfile());
    } catch {
      setNotice({ kind: "error", text: tm("The profile could not be loaded.") });
    }
  }, [take, tm]);

  useEffect(() => {
    void load();
  }, [load]);

  const tasks = tasksText
    .split("\n")
    .map((t) => t.trim())
    .filter(Boolean);
  const tooManyTasks = tasks.length > MAX_TASKS || tasks.some((t) => t.length > MAX_TASK);

  async function save() {
    if (!state || busy) return;
    setBusy(true);
    setNotice(null);
    try {
      take(await saveMyProfile({ ...draft, tasks }, state.revision));
      setNotice({ kind: "ok", text: tm("Profile saved.") });
    } catch (err) {
      if (err instanceof AdapterError && err.code === "profile_changed") {
        await load();
        setNotice({
          kind: "error",
          text: tm(
            "Your profile was changed in another window. The latest version is shown; make your changes again.",
          ),
        });
      } else if (err instanceof AdapterError && err.code === "invalid_profile") {
        setNotice({
          kind: "error",
          text: tm("Check this field: {field}.").replace(
            "{field}",
            tm(FIELD_LABELS[err.message] ?? err.message),
          ),
        });
      } else {
        setNotice({ kind: "error", text: tm("The profile could not be saved.") });
      }
    } finally {
      setBusy(false);
    }
  }

  const text = (key: keyof typeof LIMITS, multiline = false) => (
    <div className="mb-3">
      <label className={labelClass} htmlFor={`user-profile-${key}`}>
        {tm(FIELD_LABELS[key])}
      </label>
      {multiline ? (
        <textarea
          id={`user-profile-${key}`}
          rows={3}
          maxLength={LIMITS[key]}
          value={draft[key]}
          onChange={(e) => setDraft((d) => ({ ...d, [key]: e.target.value }))}
          className={`${inputClass} resize-y`}
        />
      ) : (
        <input
          id={`user-profile-${key}`}
          maxLength={LIMITS[key]}
          value={draft[key]}
          onChange={(e) => setDraft((d) => ({ ...d, [key]: e.target.value }))}
          className={inputClass}
        />
      )}
    </div>
  );

  const choice = <K extends "style" | "address" | "language">(
    key: K,
    options: { value: UserProfile[K]; label: string }[],
  ) => (
    <div className="mb-3">
      <label className={labelClass} htmlFor={`user-profile-${key}`}>
        {tm(FIELD_LABELS[key])}
      </label>
      <select
        id={`user-profile-${key}`}
        value={draft[key]}
        onChange={(e) =>
          setDraft((d) => ({
            ...d,
            [key]: e.target.value,
            ...(key === "language" && !e.target.value ? { language_always: false } : {}),
          }))
        }
        className={inputClass}
      >
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </div>
  );

  const native = (code: string) => LANGS.find((l) => l.code === code.toUpperCase())?.native ?? code;

  return createPortal(
    <div
      className="fixed inset-0 z-[100] grid place-items-center overflow-y-auto bg-black/60 p-4 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-labelledby="user-profile-title"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
      onKeyDown={(e) => {
        if (e.key === "Escape") onClose();
      }}
    >
      <div
        className="w-full max-w-lg rounded-2xl border border-ink/10 p-4 shadow-2xl shadow-shade/60"
        style={{ backgroundColor: "var(--surface-1)" }}
      >
        <div
          id="user-profile-title"
          className="mb-1 flex items-center gap-2 text-[13px] font-semibold text-ink"
        >
          <UserRound className="h-4 w-4" style={{ color: ACCENT_TEXT }} />
          {tm("My profile")}
        </div>
        <p className="mb-4 text-[12px] text-ink/60">
          {tm(
            "The assistant uses your profile only as background: who you are and how you like answers. It is never quoted as a source, and only you can see or change it.",
          )}
        </p>

        {!state ? (
          <p className="mb-4 text-[13px] text-ink/60">{notice?.text ?? tm("Loading…")}</p>
        ) : (
          <>
            <div className="grid gap-x-3 sm:grid-cols-2">
              {text("name")}
              {text("role")}
            </div>
            {text("unit")}
            {text("responsibilities", true)}
            <div className="mb-3">
              <label className={labelClass} htmlFor="user-profile-tasks">
                {tm("Frequent tasks")}
              </label>
              <textarea
                id="user-profile-tasks"
                rows={3}
                value={tasksText}
                onChange={(e) => setTasksText(e.target.value)}
                className={`${inputClass} resize-y`}
                aria-invalid={tooManyTasks}
              />
              <p
                className={`mt-1 text-[11px] ${tooManyTasks ? "text-rose-700 dark:text-rose-300" : "text-ink/50"}`}
              >
                {tm("One task per line, at most {n}.").replace("{n}", String(MAX_TASKS))}
              </p>
            </div>
            <div className="grid gap-x-3 sm:grid-cols-3">
              {choice("style", [
                { value: "", label: tm("Default") },
                { value: "concise", label: tm("Concise") },
                { value: "detailed", label: tm("Detailed") },
                { value: "bullets", label: tm("Bullet points") },
              ])}
              {choice("address", [
                { value: "", label: tm("Default") },
                { value: "informal", label: tm("Informal") },
                { value: "formal", label: tm("Formal") },
              ])}
              {choice("language", [
                { value: "", label: tm("Not set") },
                ...(["hu", "en", "de", "da"] as const).map((code) => ({
                  value: code,
                  label: native(code),
                })),
              ])}
            </div>
            <label className="mb-4 flex items-start gap-2 text-[12.5px] text-ink/75">
              <input
                type="checkbox"
                className="mt-0.5"
                disabled={!draft.language}
                checked={draft.language_always}
                onChange={(e) => setDraft((d) => ({ ...d, language_always: e.target.checked }))}
              />
              {tm("Always answer in this language, even when I ask in another one")}
            </label>
          </>
        )}

        {notice && state && (
          <p
            role="status"
            className={`mb-3 text-[12px] ${notice.kind === "ok" ? "text-ink/70" : "text-rose-700 dark:text-rose-300"}`}
          >
            {notice.text}
          </p>
        )}

        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-ink/10 px-3 py-1.5 text-xs text-ink/70 transition hover:bg-ink/5"
          >
            {tm("Close")}
          </button>
          <button
            type="button"
            onClick={() => void save()}
            disabled={!state || busy || tooManyTasks}
            className="rounded-lg px-3 py-1.5 text-xs font-medium disabled:opacity-50"
            style={{ backgroundColor: ACCENT, color: ON_ACCENT }}
          >
            {tm(busy ? "Saving…" : "Save")}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
