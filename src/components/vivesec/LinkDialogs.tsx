// Linking a local account of a paired AI Box to its ViVeSecBox user (P3).
//
// The local account asks for a short code on the box's own web page
// (WebLinkDialog); its ViVeSecBox user types it in the AI opened from the
// ViVeSecBox (BoxLinkDialog), checks whose account it is, and approves. Then the
// local account also reaches that user's drives on the web page, and the
// ViVeSecBox user sees the account's rooms read-only. Nobody else can make a link.

import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Link2, Loader2, X } from "lucide-react";

import { fetchGateSession, gateLinkRemove, gateLinkStart } from "@/lib/auth/client";
import {
  LinkCallError,
  linkConfirm,
  linkPreview,
  type LinkedAccount,
} from "@/lib/rag/adapter-client";
import { ACCENT, ACCENT_TEXT, ON_ACCENT } from "./brand";
import { useLang } from "./i18n";

const ERROR_TEXT: Record<string, string> = {
  invalid_code: "The code is wrong or has expired. Ask for a new code on the AI Box's web page.",
  too_many_attempts: "Too many wrong codes. Wait a few minutes and try again.",
  already_linked: "This account or this ViVeSecBox user is already linked.",
  tunnel_map_unusable: "The link cannot be saved now. Ask the administrator of the AI Box.",
  password_change_required: "Change your temporary password first.",
  app_forbidden: "Your account has no access to this app.",
  csrf: "The page has expired. Reload it and try again.",
};

function errorText(code: string, tm: (s: string) => string): string {
  return tm(ERROR_TEXT[code] ?? "The link service is not available. Try again in a minute.");
}

const POLL_MS = 5_000;

function Dialog({
  title,
  onClose,
  children,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
}) {
  const { tm } = useLang();
  return createPortal(
    <div className="fixed inset-0 z-[120] flex items-center justify-center p-4">
      <button
        type="button"
        className="absolute inset-0 bg-black/60 backdrop-blur-sm"
        onClick={onClose}
        aria-label={tm("Close")}
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className="relative w-full max-w-md rounded-2xl border border-ink/10 bg-surface-3 p-5 text-ink shadow-2xl shadow-shade/60"
      >
        <div className="mb-4 flex items-center gap-2">
          <Link2 className="h-4 w-4" style={{ color: ACCENT_TEXT }} />
          <h2 className="flex-1 text-sm font-semibold">{title}</h2>
          <button
            type="button"
            onClick={onClose}
            aria-label={tm("Close")}
            className="rounded-md p-1 text-ink/60 transition hover:bg-ink/10 hover:text-ink"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        {children}
      </div>
    </div>,
    document.body,
  );
}

function Primary({
  busy,
  onClick,
  type = "button",
  children,
}: {
  busy?: boolean;
  onClick?: () => void;
  type?: "button" | "submit";
  children: ReactNode;
}) {
  return (
    <button
      type={type}
      onClick={onClick}
      disabled={busy}
      className="inline-flex items-center justify-center gap-2 rounded-lg px-3.5 py-2 text-xs font-semibold transition hover:brightness-110 disabled:opacity-60"
      style={{ backgroundColor: ACCENT, color: ON_ACCENT }}
    >
      {busy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
      {children}
    </button>
  );
}

function Secondary({ onClick, children }: { onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="rounded-lg px-3 py-2 text-xs text-ink/70 transition hover:bg-ink/10 hover:text-ink"
    >
      {children}
    </button>
  );
}

function ErrorLine({ text }: { text: string }) {
  if (!text) return null;
  return (
    <p
      role="alert"
      className="mb-3 rounded-lg border border-rose-400/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-800 dark:text-rose-100"
    >
      {text}
    </p>
  );
}

const Text = ({ children }: { children: ReactNode }) => (
  <p className="mb-3 text-xs leading-relaxed text-ink/75">{children}</p>
);

/**
 * The box's own web page: the signed-in local account makes a code for its
 * ViVeSecBox user, or removes its link. `linkedTo`: the ViVeSecBox user it is
 * linked to now. `onChanged` reports a link made or removed.
 */
export function WebLinkDialog({
  linkedTo,
  onClose,
  onChanged,
}: {
  linkedTo: string | null;
  onClose: () => void;
  onChanged: (vvsUser: string | null) => void;
}) {
  const { tm } = useLang();
  const [code, setCode] = useState<{ code: string; expiresAt: number } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirmRemove, setConfirmRemove] = useState(false);

  // While a code is open, watch for the ViVeSecBox user's approval.
  useEffect(() => {
    if (!code || linkedTo) return;
    const timer = window.setInterval(() => {
      if (Date.now() / 1000 > code.expiresAt) {
        setCode(null);
        return;
      }
      void fetchGateSession().then((s) => {
        if (s.ok && s.standalone && s.authenticated && s.vvs_link) onChanged(s.vvs_link);
      });
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [code, linkedTo, onChanged]);

  async function start() {
    setBusy(true);
    setError("");
    const reply = await gateLinkStart();
    setBusy(false);
    if (!reply.ok) {
      setError(errorText(reply.error, tm));
      return;
    }
    setCode({ code: reply.code, expiresAt: reply.expires_at });
  }

  async function remove() {
    setBusy(true);
    setError("");
    const reply = await gateLinkRemove();
    setBusy(false);
    setConfirmRemove(false);
    if (!reply.ok) {
      setError(errorText(reply.error, tm));
      return;
    }
    setCode(null);
    onChanged(null);
  }

  const until = code
    ? new Date(code.expiresAt * 1000).toLocaleTimeString([], {
        hour: "2-digit",
        minute: "2-digit",
      })
    : "";

  return (
    <Dialog title={tm("Link to the ViVeSecBox")} onClose={onClose}>
      <ErrorLine text={error} />
      {linkedTo ? (
        <>
          <Text>
            {tm("This account is linked to the ViVeSecBox user {user}.").replace(
              "{user}",
              linkedTo,
            )}{" "}
            {tm(
              "Here you also reach that user's drives; in the ViVeSecBox that user sees your rooms read-only.",
            )}
          </Text>
          <div className="flex justify-end gap-2">
            {confirmRemove ? (
              <>
                <Secondary onClick={() => setConfirmRemove(false)}>{tm("Cancel")}</Secondary>
                <Primary busy={busy} onClick={() => void remove()}>
                  {tm("Remove the link")}
                </Primary>
              </>
            ) : (
              <Secondary onClick={() => setConfirmRemove(true)}>{tm("Remove the link")}</Secondary>
            )}
          </div>
        </>
      ) : code ? (
        <>
          <Text>
            {tm(
              "Open the AI from the ViVeSecBox, signed in as your own ViVeSecBox user, choose Local account and type this code:",
            )}
          </Text>
          <div
            className="mb-2 select-all rounded-xl border border-ink/10 bg-ink/5 py-3 text-center font-mono text-2xl tracking-[0.2em]"
            aria-live="polite"
          >
            {code.code}
          </div>
          <p className="mb-4 text-center text-[11px] text-ink/55">
            {tm("Valid until {time}. This window notices when the link is made.").replace(
              "{time}",
              until,
            )}
          </p>
          <div className="flex justify-end">
            <Secondary onClick={onClose}>{tm("Close")}</Secondary>
          </div>
        </>
      ) : (
        <>
          <Text>
            {tm(
              "Link this account to your own ViVeSecBox user: then you also reach that user's drives here, and in the ViVeSecBox that user sees your rooms read-only.",
            )}
          </Text>
          <Text>
            {tm(
              "You get a short code; your ViVeSecBox user types it and approves the link. Only link your own users.",
            )}
          </Text>
          <div className="flex justify-end gap-2">
            <Secondary onClick={onClose}>{tm("Cancel")}</Secondary>
            <Primary busy={busy} onClick={() => void start()}>
              {tm("Create a code")}
            </Primary>
          </div>
        </>
      )}
    </Dialog>
  );
}

/**
 * The AI opened from the ViVeSecBox: the signed-in ViVeSecBox user types the
 * code of its local account, sees whose account it is, and approves.
 */
export function BoxLinkDialog({
  linked,
  onClose,
  onChanged,
}: {
  linked: LinkedAccount;
  onClose: () => void;
  onChanged: (account: LinkedAccount) => void;
}) {
  const { tm } = useLang();
  const [code, setCode] = useState("");
  const [preview, setPreview] = useState<LinkedAccount | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const accountName = (account: LinkedAccount) =>
    account.displayName && account.displayName !== account.username
      ? `${account.displayName} (${account.username})`
      : (account.username ?? "");

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (err) {
      setError(errorText(err instanceof LinkCallError ? err.code : "unavailable", tm));
      if (err instanceof LinkCallError && err.code === "invalid_code") setPreview(null);
    } finally {
      setBusy(false);
    }
  }

  function check(event: FormEvent) {
    event.preventDefault();
    if (busy || !code.trim()) return;
    void run(async () => setPreview(await linkPreview(code.trim())));
  }

  function approve() {
    void run(async () => {
      const account = await linkConfirm(code.trim());
      setCode("");
      setPreview(null);
      onChanged(account);
    });
  }

  return (
    <Dialog title={tm("Local account")} onClose={onClose}>
      <ErrorLine text={error} />
      {linked.username ? (
        <>
          <Text>
            {tm("Your ViVeSecBox user is linked to the local account {account}.").replace(
              "{account}",
              accountName(linked),
            )}{" "}
            {tm(
              "You see its rooms here read-only. The link is removed by that account or by an administrator of the AI Box.",
            )}
          </Text>
          <div className="flex justify-end">
            <Secondary onClick={onClose}>{tm("Close")}</Secondary>
          </div>
        </>
      ) : preview ? (
        <>
          <Text>
            {tm("The code belongs to the local account {account}.").replace(
              "{account}",
              accountName(preview),
            )}
          </Text>
          <Text>
            {tm(
              "If you approve, that account reaches your drives on the AI Box's own web page, and you see its rooms here read-only. Only approve your own account.",
            )}
          </Text>
          <div className="flex justify-end gap-2">
            <Secondary onClick={() => setPreview(null)}>{tm("Cancel")}</Secondary>
            <Primary busy={busy} onClick={approve}>
              {tm("Approve the link")}
            </Primary>
          </div>
        </>
      ) : (
        <form onSubmit={check} noValidate>
          <Text>
            {tm(
              "Link your ViVeSecBox user to your local account of the AI Box. Ask for a code on the AI Box's web page (Account menu, Link to the ViVeSecBox) and type it here.",
            )}
          </Text>
          <label className="mb-4 block">
            <span className="mb-1.5 block text-xs font-medium text-ink/70">{tm("Code")}</span>
            <input
              value={code}
              onChange={(e) => setCode(e.target.value.slice(0, 16))}
              autoComplete="off"
              autoFocus
              spellCheck={false}
              placeholder="XXXX-XXXX"
              className="w-full rounded-lg border border-ink/15 bg-ink/5 px-3 py-2.5 font-mono text-sm uppercase tracking-widest text-ink outline-none transition placeholder:text-ink/30 focus:border-brand-soft focus:ring-2 focus:ring-[#8C49E9]/40"
            />
          </label>
          <div className="flex justify-end gap-2">
            <Secondary onClick={onClose}>{tm("Cancel")}</Secondary>
            <Primary busy={busy} type="submit">
              {tm("Check the code")}
            </Primary>
          </div>
        </form>
      )}
    </Dialog>
  );
}
