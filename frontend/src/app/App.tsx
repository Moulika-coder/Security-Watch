import type { ReactNode } from "react";
import { AuthProvider, useAuth } from "../context/auth";
import { formatTime, personLabel, timeAgo } from "../utils/format";
import { api } from "../services/api";
import { useAction } from "../hooks/useApi";
import { LiveProvider, useLive } from "../services/live";
import Cameras from "../pages/Cameras";
import Dashboard from "../pages/Dashboard";
import IncidentDetail from "../pages/IncidentDetail";
import Incidents from "../pages/Incidents";
import Login from "../pages/Login";
import People from "../pages/People";
import Settings from "../pages/Settings";
import { Link, navigate, usePath } from "./router";
import { Badge, Button, Loading, Notice } from "../components/ui";

const NAV = [
  { to: "/", label: "Dashboard" },
  { to: "/incidents", label: "Incidents" },
  { to: "/people", label: "People" },
  { to: "/cameras", label: "Cameras" },
  { to: "/settings", label: "Settings" },
];

function AlarmBanner() {
  const { active, apply } = useLive();
  const { busy, error, run } = useAction();
  const open = active.filter((i) => i.status === "open");
  if (open.length === 0) return null;

  return (
    <div role="alert" className="border-b-(length:--border-width-strong) border-danger bg-danger text-danger-contrast">
      <ul className="mx-auto max-w-(--layout-content-max) space-y-2 px-4 py-3">
        {open.map((incident) => (
          <li key={incident.id} className="flex flex-wrap items-center justify-between gap-3">
            <span>
              <strong>FALL DETECTED</strong> - {incident.camera_name} - {personLabel(incident.person_name)} -{" "}
              {timeAgo(incident.detected_at)} ({formatTime(incident.detected_at)})
            </span>
            <span className="flex gap-2">
              <Button
                disabled={busy}
                onClick={() => run(async () => apply(await api.act(incident.id, "acknowledge")))}
              >
                Acknowledge
              </Button>
              <Button onClick={() => navigate(`/incidents/${incident.id}`)}>View</Button>
            </span>
          </li>
        ))}
        {error && (
          <li>
            <Notice>{error}</Notice>
          </li>
        )}
      </ul>
    </div>
  );
}

function Shell({ children }: { children: ReactNode }) {
  const { user, signOut } = useAuth();
  const { connected, soundOn, toggleSound } = useLive();
  const path = usePath();
  const items = NAV.filter((item) => item.to !== "/people" || user);

  return (
    <>
      <AlarmBanner />
      <header className="border-b border-border bg-surface">
        <div className="mx-auto flex max-w-(--layout-content-max) flex-wrap items-center gap-x-6 gap-y-2 px-4 py-2">
          <span className="font-bold">Fall Guard</span>
          <nav aria-label="Main" className="flex flex-1 flex-wrap gap-1">
            {items.map((item) => {
              const current = item.to === "/" ? path === "/" : path.startsWith(item.to);
              return (
                <Link
                  key={item.to}
                  to={item.to}
                  aria-current={current ? "page" : undefined}
                  className={`rounded-md px-3 py-2 text-sm font-medium ${
                    current ? "bg-primary-soft text-primary" : "text-text-muted hover:bg-surface-muted hover:text-text"
                  }`}
                >
                  {item.label}
                </Link>
              );
            })}
          </nav>
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <Badge tone={connected ? "success" : "warning"}>{connected ? "Live" : "Reconnecting"}</Badge>
            <Button onClick={() => void toggleSound()} aria-pressed={soundOn}>
              Alarm sound: {soundOn ? "on" : "off"}
            </Button>
            <span className="text-text-muted">{user?.full_name}</span>
            <Button variant="ghost" onClick={signOut}>
              Sign out
            </Button>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-(--layout-content-max) px-4 py-6">{children}</main>
    </>
  );
}

function Routes() {
  const path = usePath();
  const incident = /^\/incidents\/(\d+)$/.exec(path);
  if (incident) return <IncidentDetail id={Number(incident[1])} />;
  switch (path) {
    case "/incidents":
      return <Incidents />;
    case "/people":
      return <People />;
    case "/cameras":
      return <Cameras />;
    case "/settings":
      return <Settings />;
    default:
      return <Dashboard />;
  }
}

function Gate() {
  const { user, loading } = useAuth();
  if (loading) return <Loading />;
  if (!user) return <Login />;
  return (
    <LiveProvider>
      <Shell>
        <Routes />
      </Shell>
    </LiveProvider>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <Gate />
    </AuthProvider>
  );
}
