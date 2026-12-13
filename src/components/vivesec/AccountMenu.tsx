import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { ChevronDown, KeyRound, Link2, LogOut, Settings2, UserRound } from "lucide-react";

import { readAdapterSystem, readAuthSystem, type TimezoneSummary } from "@/lib/auth/admin-client";
import { fetchGateSession, gateLogout, gatePath } from "@/lib/auth/client";
import {
  ADMIN_PATH,
  ADMIN_ROLE,
  LOGIN_PATH,
  PASSWORD_PATH,
  type GateUser,
} from "@/lib/auth/protocol";
import {
  adapterSession,
  embeddedAccount,
  isEmbedded,
  isMatrixEmbed,
  linkStatus,
  type LinkedAccount,
} from "@/lib/rag/adapter-client";
import { EmbeddedAdmin } from "./admin/AdminPage";
import { needsAttention } from "./admin/status";
import { offersTimezone, TimezoneOffer } from "./admin/TimezoneOffer";
import { ACCENT_TEXT } from "./brand";
import { useLang } from "./i18n";
import { BoxLinkDialog, WebLinkDialog } from "./LinkDialogs";

// Linking a local account to its ViVeSecBox user (P3) is kept but not offered:
// the box's own web page is used only where there is no ViVeSecBox to link to.
// An existing link keeps working; set to true to offer the dialogs again.
const SHOW_ACCOUNT_LINKS = false;

// "Later" on the time zone offer holds for this browser session.
const ZONE_LATER_KEY = "vivesec.timezone-offer-later";

function zoneOfferPostponed(): boolean {
  try {
    return window.sessionStorage.getItem(ZONE_LATER_KEY) === "1";
  } catch {
    return false;
  }
}

/**
 * The signed-in user of a standalone box, with password change and sign-out.
 * Renders nothing on a box in vivesecbox mode or in the ViVeSecBox embedding,
 * where the ViVeSecBox owns the login, with two exceptions: in the embedding an
 * administrator account (the Matrix tunnel's, or on a paired box's tile the
 * ViVeSecBox user's local account) gets the administration page, opened over
 * the app; and inside the AI of a paired box the ViVeSecBox user may link its
 * local account. On the web page of a paired box the local account may link
 * itself too. Both link entries are hidden while SHOW_ACCOUNT_LINKS is false.
 */
export function AccountMenu() {
  const { tm } = useLang();
  const [user, setUser] = useState<GateUser | null>(null);
  const [embedded, setEmbedded] = useState(false);
  const [adminOpen, setAdminOpen] = useState(false);
  const [open, setOpen] = useState(false);
  const [attention, setAttention] = useState(false);
  const [zone, setZone] = useState<TimezoneSummary | null>(null);
  const [zoneLater, setZoneLater] = useState(false);
  const [paired, setPaired] = useState(false);
  const [vvsLink, setVvsLink] = useState<string | null>(null);
  const [boxLink, setBoxLink] = useState<LinkedAccount | null>(null);
  const [linkOpen, setLinkOpen] = useState(false);
  // The rooms of the page change with the link: reload when the dialog closes.
  const [linkChanged, setLinkChanged] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  const onWebLinkChanged = useCallback((vvsUser: string | null) => {
    setVvsLink(vvsUser);
    setLinkChanged(true);
  }, []);
  const onBoxLinkChanged = useCallback((account: LinkedAccount) => {
    setBoxLink(account);
    setLinkChanged(true);
  }, []);
  const closeLink = () => {
    setLinkOpen(false);
    if (linkChanged) window.location.reload();
  };

  useEffect(() => {
    let cancelled = false;
    const checkAttention = async () => {
      // The clock and the virus definitions, so an administrator notices a
      // problem without opening the administration page.
      const [auth, adapter] = await Promise.all([
        readAuthSystem().catch(() => null),
        readAdapterSystem().catch(() => null),
      ]);
      if (!cancelled) {
        setAttention(needsAttention(auth, adapter));
        setZone(adapter?.timezone ?? null);
        setZoneLater(zoneOfferPostponed());
      }
    };
    if (isEmbedded()) {
      if (!isMatrixEmbed() && SHOW_ACCOUNT_LINKS) {
        // 404 everywhere but on the ViVeSecBox channel of a paired box.
        void linkStatus()
          .then((account) => {
            if (!cancelled) setBoxLink(account);
          })
          .catch(() => undefined);
        return () => {
          cancelled = true;
        };
      }
      // The Matrix tunnel's account, or on a paired box's tile the ViVeSecBox
      // user's local account: an administrator gets the administration page.
      void adapterSession()
        .then(async (s) => {
          const account = embeddedAccount(s);
          if (cancelled || !account?.roles.includes(ADMIN_ROLE)) return;
          setEmbedded(true);
          setUser({
            username: account.username,
            display_name: account.displayName || s.name,
            source: "local",
            roles: account.roles,
            drives: [],
          });
          await checkAttention();
        })
        .catch(() => undefined);
      return () => {
        cancelled = true;
      };
    }
    void fetchGateSession().then(async (s) => {
      if (cancelled || !s.ok || !s.standalone || !s.authenticated) return;
      setUser(s.user);
      setPaired(s.paired);
      setVvsLink(s.vvs_link);
      if (!s.user.roles.includes(ADMIN_ROLE)) return;
      await checkAttention();
    });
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

  if (boxLink) {
    const linked = boxLink.username !== null;
    return (
      <>
        <button
          type="button"
          onClick={() => setLinkOpen(true)}
          title={
            linked
              ? tm("Linked to the local account {account}").replace(
                  "{account}",
                  boxLink.username ?? "",
                )
              : tm("Link your local account")
          }
          className="inline-flex max-w-[12rem] items-center gap-1.5 rounded-full border border-ink/10 bg-ink/5 px-2.5 py-1.5 text-xs text-ink/85 transition hover:bg-ink/10"
        >
          <Link2 className="h-3.5 w-3.5 shrink-0" style={{ color: ACCENT_TEXT }} />
          <span className="hidden truncate sm:inline">
            {linked ? boxLink.displayName || boxLink.username : tm("Local account")}
          </span>
        </button>
        {linkOpen && (
          <BoxLinkDialog linked={boxLink} onClose={closeLink} onChanged={onBoxLinkChanged} />
        )}
      </>
    );
  }

  if (!user) return null;
  const name = user.display_name || user.username;

  async function signOut() {
    await gateLogout();
    window.location.assign(gatePath(LOGIN_PATH));
  }

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        title={tm("Account")}
        className="relative inline-flex max-w-[12rem] items-center gap-1.5 rounded-full border border-ink/10 bg-ink/5 px-2.5 py-1.5 text-xs text-ink/85 transition hover:bg-ink/10"
      >
        <UserRound className="h-3.5 w-3.5 shrink-0" style={{ color: ACCENT_TEXT }} />
        <span className="hidden truncate sm:inline">{name}</span>
        <ChevronDown
          className={`h-3.5 w-3.5 shrink-0 text-ink/50 transition-transform ${open ? "rotate-180" : ""}`}
        />
        {attention && (
          <span
            className="absolute -right-0.5 -top-0.5 h-2.5 w-2.5 rounded-full bg-amber-400"
            title={tm("Needs attention")}
          />
        )}
      </button>
      {open && (
        <div
          role="menu"
          className="absolute right-0 z-50 mt-2 w-64 overflow-hidden rounded-xl border border-ink/10 bg-surface-3 py-1 shadow-2xl shadow-shade/60"
        >
          <div className="border-b border-ink/5 px-3 py-2">
            <div className="truncate text-[13px] text-ink">{name}</div>
            {user.display_name && (
              <div className="truncate text-[11px] text-ink/50">{user.username}</div>
            )}
            {!embedded && paired && vvsLink && (
              <div className="mt-1 truncate text-[11px] text-ink/50">
                {tm("ViVeSecBox user: {user}").replace("{user}", vvsLink)}
              </div>
            )}
            {!embedded && !vvsLink && user.drives.length === 0 && (
              <p className="mt-1.5 text-[11px] text-amber-800/90 dark:text-amber-100/90">
                {tm("No rooms are assigned to you yet. Ask the administrator for access.")}
              </p>
            )}
          </div>
          {user.roles.includes(ADMIN_ROLE) &&
            (embedded ? (
              <button
                role="menuitem"
                type="button"
                onClick={() => {
                  setOpen(false);
                  setAdminOpen(true);
                }}
                className="flex w-full items-center gap-2 px-3 py-2.5 text-left text-[13px] text-ink/80 transition hover:bg-ink/5 hover:text-brand-soft"
              >
                <Settings2 className="h-3.5 w-3.5" />
                {tm("Administration")}
                {attention && (
                  <span className="ml-auto text-[11px] text-amber-800 dark:text-amber-200">
                    {tm("Needs attention")}
                  </span>
                )}
              </button>
            ) : (
              <a
                role="menuitem"
                href={gatePath(ADMIN_PATH)}
                className="flex w-full items-center gap-2 px-3 py-2.5 text-left text-[13px] text-ink/80 transition hover:bg-ink/5 hover:text-brand-soft"
              >
                <Settings2 className="h-3.5 w-3.5" />
                {tm("Administration")}
                {attention && (
                  <span className="ml-auto text-[11px] text-amber-800 dark:text-amber-200">
                    {tm("Needs attention")}
                  </span>
                )}
              </a>
            ))}
          {SHOW_ACCOUNT_LINKS && !embedded && paired && (
            <button
              role="menuitem"
              type="button"
              onClick={() => {
                setOpen(false);
                setLinkOpen(true);
              }}
              className="flex w-full items-center gap-2 px-3 py-2.5 text-left text-[13px] text-ink/80 transition hover:bg-ink/5 hover:text-brand-soft"
            >
              <Link2 className="h-3.5 w-3.5" />
              {tm("Link to the ViVeSecBox")}
            </button>
          )}
          {!embedded && user.source !== "ldap" && (
            <a
              role="menuitem"
              href={gatePath(PASSWORD_PATH)}
              className="flex w-full items-center gap-2 px-3 py-2.5 text-left text-[13px] text-ink/80 transition hover:bg-ink/5 hover:text-brand-soft"
            >
              <KeyRound className="h-3.5 w-3.5" />
              {tm("Change password")}
            </a>
          )}
          {!embedded && (
            <button
              role="menuitem"
              type="button"
              onClick={() => void signOut()}
              className="flex w-full items-center gap-2 px-3 py-2.5 text-left text-[13px] text-ink/80 transition hover:bg-ink/5 hover:text-brand-soft"
            >
              <LogOut className="h-3.5 w-3.5" />
              {tm("Sign out")}
            </button>
          )}
        </div>
      )}
      {linkOpen && (
        <WebLinkDialog linkedTo={vvsLink} onClose={closeLink} onChanged={onWebLinkChanged} />
      )}
      {adminOpen &&
        createPortal(
          <div
            className="fixed inset-0 z-[100] overflow-y-auto"
            style={{ backgroundColor: "var(--surface-0)" }}
          >
            <EmbeddedAdmin onClose={() => setAdminOpen(false)} />
          </div>,
          document.body,
        )}
      {!adminOpen &&
        !zoneLater &&
        zone &&
        offersTimezone(zone) &&
        user.roles.includes(ADMIN_ROLE) &&
        createPortal(
          <div className="fixed bottom-4 right-4 z-[90] w-[min(26rem,calc(100vw-2rem))] shadow-2xl shadow-shade/60">
            <div className="rounded-xl bg-surface-3">
              <TimezoneOffer
                zone={zone}
                onDone={() => window.setTimeout(() => setZone(null), 8000)}
                onOther={() => {
                  if (embedded) setAdminOpen(true);
                  else window.location.assign(gatePath(ADMIN_PATH));
                }}
                onLater={() => {
                  try {
                    window.sessionStorage.setItem(ZONE_LATER_KEY, "1");
                  } catch {
                    // without storage the offer only hides until the next page load
                  }
                  setZoneLater(true);
                }}
              />
            </div>
          </div>,
          document.body,
        )}
    </div>
  );
}
