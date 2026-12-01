import type { ReactNode } from "react";
import { AuthProvider, useAuth } from "../context/auth";
import { LiveProvider, useLive } from "../services/live";
import Cameras from "../pages/Cameras";
import Dashboard from "../pages/Dashboard";
import IncidentDetail from "../pages/IncidentDetail";
import Incidents from "../pages/Incidents";
import Login from "../pages/Login";
import People from "../pages/People";
import Settings from "../pages/Settings";
import TestVideos from "../pages/TestVideos";
import { Link, usePath } from "./router";
import { Badge, Button, Loading } from "../components/ui";

const NAV = [
  { to: "/", label: "Dashboard" },
  { to: "/incidents", label: "Incidents" },
  { to: "/people", label: "People" },
  { to: "/cameras", label: "Cameras" },
  { to: "/videos", label: "Test videos" },
  { to: "/settings", label: "Settings" },
];

function Shell({ children }: { children: ReactNode }) {
  const { user, signOut } = useAuth();
  const { connected } = useLive();
  const path = usePath();
  const items = NAV.filter((item) => item.to !== "/people" || user);

  return (
    <>
      <header className="border-b border-border bg-surface">
        <div className="mx-auto flex max-w-(--layout-content-max) flex-wrap items-center gap-x-6 gap-y-2 px-4 py-2">
          <span className="font-bold">Security Watch</span>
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
    case "/videos":
      return <TestVideos />;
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
