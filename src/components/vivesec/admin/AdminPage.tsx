// Administration page of a standalone box (E27 S7): users, AD group mapping,
// rooms and permissions, two-factor resets, the clock and virus definitions,
// the company profile (E12), the organisation's templates (E18), the event
// logs, the updates and the shutdown (E70) of a Matrix box (E07). Only for users with
// the admin role; the login gate and both backends check that again on every
// call. Inside the Matrix app in the ViVeSecBox (E07b) the same page opens over
// the app (EmbeddedAdmin) and its calls go through the tunnel gateway.

import { useCallback, useEffect, useState } from "react";
import {
  ArrowLeft,
  Building2,
  CalendarClock,
  CalendarDays,
  DoorOpen,
  Download,
  FileSearch,
  FileText,
  Gauge,
  Loader2,
  MessageSquareText,
  Network,
  Percent,
  Power,
  ScrollText,
  Users,
} from "lucide-react";

import {
  listRooms,
  listUsers,
  readAdapterSystem,
  readAuthSystem,
  readDirectory,
  type AdapterSystem,
  type AdminUser,
  type AuthSystemReading,
  type DirectoryInfo,
  type Room,
} from "@/lib/auth/admin-client";
import { currentApp } from "@/lib/app-switch";
import { fetchGateSession, gatePath } from "@/lib/auth/client";
import { ADMIN_ROLE, LOGIN_PATH } from "@/lib/auth/protocol";
import { adapterSession, embeddedAccount } from "@/lib/rag/adapter-client";
import { GateLogo, LanguagePicker } from "../AuthPages";
import { ACCENT_TEXT } from "../brand";
import { LanguageProvider, useLang } from "../i18n";
import { MatrixMark } from "../MatrixMark";
import { ThemeToggle } from "../ThemeControls";
import { CaseNumbersTab } from "./CaseNumbersTab";
import { CompanyTab } from "./CompanyTab";
import { DirectoryTab } from "./DirectoryTab";
import { EventsTab } from "./EventsTab";
import { OverviewTab } from "./OverviewTab";
import { PowerTab } from "./PowerTab";
import { QuestionsTab } from "./QuestionsTab";
import { RoomsTab } from "./RoomsTab";
import { SchedulesTab } from "./SchedulesTab";
import { needsAttention } from "./status";
import { TemplatesTab } from "./TemplatesTab";
import { offersTimezone, TimezoneOffer } from "./TimezoneOffer";
import { UpdatesTab } from "./UpdatesTab";
import { UsersTab } from "./UsersTab";
import { VatRatesTab } from "./VatRatesTab";
import { WorkCalendarTab } from "./WorkCalendarTab";
import { errorText } from "./ui";

type Tab =
  | "overview"
  | "users"
  | "rooms"
  | "directory"
  | "company"
  | "casenumbers"
  | "vatrates"
  | "templates"
  | "questions"
  | "schedules"
  | "calendar"
  | "events"
  | "updates"
  | "power";

type Gate =
  | { state: "loading" }
  | { state: "not_standalone" }
  | { state: "ready"; me: string; app: string };

/**
 * `onClose` set: the page runs inside the Matrix app in the ViVeSecBox (E07b),
 * over the chat instead of on its own route. The signed-in user and the roles
 * come from the box's /init answer (the tunnel's identity token); the calls go
 * through the frame socket (admin-client.ts).
 */
function AdminScreen({ onClose }: { onClose?: () => void }) {
  const { tm } = useLang();
  const embedded = onClose !== undefined;
  const [gate, setGate] = useState<Gate>({ state: "loading" });
  const [tab, setTab] = useState<Tab>("overview");

  const [authSystem, setAuthSystem] = useState<AuthSystemReading | null>(null);
  const [adapterSystem, setAdapterSystem] = useState<AdapterSystem | null>(null);
  const [authError, setAuthError] = useState("");
  const [adapterError, setAdapterError] = useState("");
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [usersError, setUsersError] = useState("");
  const [rooms, setRooms] = useState<Room[]>([]);
  const [roomsError, setRoomsError] = useState("");
  const [directory, setDirectory] = useState<DirectoryInfo | null>(null);
  const [directoryError, setDirectoryError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (onClose) {
      void adapterSession()
        .then((s) => {
          const account = embeddedAccount(s);
          if (account?.roles.includes(ADMIN_ROLE))
            setGate({ state: "ready", me: account.username, app: currentApp() });
          else onClose();
        })
        .catch(() => onClose());
      return;
    }
    void fetchGateSession().then((s) => {
      if (!s.ok) return;
      if (!s.standalone) setGate({ state: "not_standalone" });
      else if (!s.authenticated) window.location.assign(gatePath(LOGIN_PATH));
      else if (!s.user.roles.includes(ADMIN_ROLE)) window.location.assign(gatePath("/"));
      else setGate({ state: "ready", me: s.user.username, app: s.app });
    });
  }, [onClose]);

  const loadSystem = useCallback(async () => {
    setBusy(true);
    await Promise.all([
      readAuthSystem()
        .then((r) => {
          setAuthSystem(r);
          setAuthError("");
        })
        .catch((err) => setAuthError(errorText(err, tm))),
      readAdapterSystem()
        .then((r) => {
          setAdapterSystem(r);
          setAdapterError("");
        })
        .catch((err) => setAdapterError(errorText(err, tm))),
    ]);
    setBusy(false);
  }, [tm]);

  const loadUsers = useCallback(async () => {
    try {
      setUsers(await listUsers());
      setUsersError("");
    } catch (err) {
      setUsersError(errorText(err, tm));
    }
  }, [tm]);

  const loadRooms = useCallback(async () => {
    try {
      setRooms((await listRooms()).rooms);
      setRoomsError("");
    } catch (err) {
      setRoomsError(errorText(err, tm));
    }
  }, [tm]);

  // The AD group map belongs to the main app only (per-app maps: not yet).
  const hasDirectory = gate.state !== "ready" || gate.app === "main";

  const loadDirectory = useCallback(async () => {
    if (!hasDirectory) return;
    try {
      setDirectory(await readDirectory());
      setDirectoryError("");
    } catch (err) {
      setDirectoryError(errorText(err, tm));
    }
  }, [tm, hasDirectory]);

  const reloadAll = useCallback(async () => {
    setBusy(true);
    await Promise.all([loadUsers(), loadRooms(), loadDirectory()]);
    setBusy(false);
  }, [loadUsers, loadRooms, loadDirectory]);

  useEffect(() => {
    if (gate.state !== "ready") return;
    void loadSystem();
    void reloadAll();
  }, [gate.state, loadSystem, reloadAll]);

  if (gate.state === "loading") {
    return (
      <div
        className="flex min-h-screen items-center justify-center"
        style={{ backgroundColor: "var(--surface-0)" }}
      >
        <Loader2 className="h-6 w-6 animate-spin text-ink/60" />
      </div>
    );
  }

  const attention = needsAttention(authSystem, adapterSystem);
  const tabs: { id: Tab; label: string; icon: React.ReactNode; dot?: boolean }[] = [
    { id: "overview", label: tm("Overview"), icon: <Gauge className="h-4 w-4" />, dot: attention },
    { id: "users", label: tm("Users"), icon: <Users className="h-4 w-4" /> },
    { id: "rooms", label: tm("Rooms and permissions"), icon: <DoorOpen className="h-4 w-4" /> },
    ...(hasDirectory
      ? [{ id: "directory" as Tab, label: tm("AD groups"), icon: <Network className="h-4 w-4" /> }]
      : []),
    { id: "company", label: tm("Company profile"), icon: <Building2 className="h-4 w-4" /> },
    { id: "casenumbers", label: tm("Case numbers"), icon: <FileSearch className="h-4 w-4" /> },
    { id: "vatrates", label: tm("VAT rates"), icon: <Percent className="h-4 w-4" /> },
    { id: "templates", label: tm("Templates"), icon: <FileText className="h-4 w-4" /> },
    {
      id: "questions",
      label: tm("Questions from the documents"),
      icon: <MessageSquareText className="h-4 w-4" />,
    },
    { id: "schedules", label: tm("Schedules"), icon: <CalendarClock className="h-4 w-4" /> },
    { id: "calendar", label: tm("Work calendar"), icon: <CalendarDays className="h-4 w-4" /> },
    { id: "events", label: tm("Event log"), icon: <ScrollText className="h-4 w-4" /> },
    { id: "updates", label: tm("Updates"), icon: <Download className="h-4 w-4" /> },
    { id: "power", label: tm("Shut down and restart"), icon: <Power className="h-4 w-4" /> },
  ];

  return (
    <div
      className="min-h-screen text-ink"
      style={{
        backgroundColor: "var(--surface-0)",
        fontFamily: "Arial, 'Liberation Sans', 'Nimbus Sans', Helvetica, sans-serif",
      }}
    >
      <header className="border-b border-ink/10">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-3 px-4 py-3">
          {embedded ? <MatrixMark /> : <GateLogo />}
          <h1 className="text-base font-semibold">{tm("Administration")}</h1>
          <div className="ml-auto flex items-center gap-3">
            {embedded ? (
              <button
                type="button"
                onClick={onClose}
                className="inline-flex items-center gap-1.5 rounded-full border border-ink/10 bg-ink/5 px-3 py-1.5 text-xs text-ink/80 transition hover:bg-ink/10"
              >
                <ArrowLeft className="h-3.5 w-3.5" />
                {tm("Back to the AI Box")}
              </button>
            ) : (
              <a
                href={gatePath("/")}
                className="inline-flex items-center gap-1.5 rounded-full border border-ink/10 bg-ink/5 px-3 py-1.5 text-xs text-ink/80 transition hover:bg-ink/10"
              >
                <ArrowLeft className="h-3.5 w-3.5" />
                {tm("Back to the AI Box")}
              </a>
            )}
            <ThemeToggle />
            <LanguagePicker />
          </div>
        </div>
      </header>
      {gate.state === "not_standalone" ? (
        <main className="mx-auto max-w-6xl px-4 py-10 text-sm text-ink/70">
          {tm(
            "This AI Box is administered by the ViVeSecBox; the administration page is only used in standalone mode.",
          )}
        </main>
      ) : (
        <main className="mx-auto max-w-6xl px-4 py-5">
          {tab !== "overview" &&
            adapterSystem?.timezone &&
            offersTimezone(adapterSystem.timezone) && (
              <div className="mb-4">
                <TimezoneOffer
                  zone={adapterSystem.timezone}
                  onDone={() => void loadSystem()}
                  onOther={() => setTab("overview")}
                />
              </div>
            )}
          <nav className="mb-4 flex flex-wrap gap-1.5" aria-label={tm("Administration")}>
            {tabs.map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => setTab(t.id)}
                aria-current={tab === t.id ? "page" : undefined}
                className={`relative inline-flex items-center gap-2 rounded-xl border px-3 py-2 text-xs transition ${
                  tab === t.id
                    ? "border-[#8C49E9] bg-[#8C49E9]/15 text-ink"
                    : "border-ink/10 bg-ink/[0.03] text-ink/70 hover:bg-ink/[0.06]"
                }`}
              >
                <span style={{ color: ACCENT_TEXT }}>{t.icon}</span>
                {t.label}
                {t.dot && (
                  <span
                    className="absolute -right-1 -top-1 h-2.5 w-2.5 rounded-full bg-amber-400"
                    aria-label={tm("Needs attention")}
                  />
                )}
              </button>
            ))}
          </nav>
          {tab === "overview" && (
            <OverviewTab
              auth={authSystem}
              adapter={adapterSystem}
              authError={authError}
              adapterError={adapterError}
              busy={busy}
              onRefresh={() => void loadSystem()}
              embedded={embedded}
            />
          )}
          {tab === "users" && (
            <UsersTab
              users={users}
              rooms={rooms}
              me={gate.me}
              busy={busy}
              error={usersError}
              onReload={() => void loadUsers()}
            />
          )}
          {tab === "rooms" && (
            <RoomsTab
              rooms={rooms}
              users={users}
              groupMap={directory?.map ?? null}
              busy={busy}
              error={roomsError}
              onReload={() => void Promise.all([loadRooms(), loadUsers()])}
            />
          )}
          {tab === "directory" && hasDirectory && (
            <DirectoryTab
              info={directory}
              rooms={rooms}
              busy={busy}
              error={directoryError}
              onReload={() => void Promise.all([loadDirectory(), loadRooms()])}
              onSaved={setDirectory}
            />
          )}
          {tab === "company" && <CompanyTab />}
          {tab === "casenumbers" && <CaseNumbersTab />}
          {tab === "vatrates" && <VatRatesTab />}
          {tab === "templates" && <TemplatesTab rooms={rooms} />}
          {tab === "questions" && <QuestionsTab />}
          {tab === "schedules" && <SchedulesTab />}
          {tab === "calendar" && <WorkCalendarTab />}
          {tab === "events" && <EventsTab />}
          {tab === "updates" && <UpdatesTab />}
          {tab === "power" && <PowerTab />}
        </main>
      )}
    </div>
  );
}

export function AdminPage() {
  return (
    <LanguageProvider>
      <AdminScreen />
    </LanguageProvider>
  );
}

/** The administration page over the Matrix app (inside its LanguageProvider). */
export function EmbeddedAdmin({ onClose }: { onClose: () => void }) {
  return <AdminScreen onClose={onClose} />;
}
