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
import { Icon, type IconName, Logo } from "../components/icons";
import { useTheme } from "../hooks/useTheme";

const NAV: { to: string; label: string; icon: IconName }[] = [
  { to: "/", label: "Dashboard", icon: "grid" },
  { to: "/incidents", label: "Incidents", icon: "bell" },
  { to: "/people", label: "People", icon: "users" },
  { to: "/cameras", label: "Cameras", icon: "camera" },
  { to: "/videos", label: "Test videos", icon: "video" },
  { to: "/settings", label: "Settings", icon: "sliders" },
];

function initials(name: string): string {
  return name
    .split(/\s+/)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? "")
    .join("");
}

function Shell({ children }: { children: ReactNode }) {
  const { user, signOut } = useAuth();
  const { connected } = useLive();
  const { theme, toggle } = useTheme();
  const path = usePath();
  const items = NAV.filter((item) => item.to !== "/people" || user);

  return (
    <div className="flex min-h-screen flex-col">
      <header className="panel sticky top-0 z-20 border-b border-border">
        <div className="mx-auto flex max-w-(--layout-content-max) flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3">
          <Link to="/" className="flex items-center gap-3">
            <Logo />
            <span className="leading-tight">
              <span className="block text-base font-bold">Security Watch</span>
              <span className="block text-xs text-text-muted xl:hidden 2xl:block">Safety and security monitoring</span>
            </span>
          </Link>
          <nav aria-label="Main" className="order-last flex w-full min-w-0 gap-1 overflow-x-auto xl:order-none xl:w-auto xl:flex-1">
            {items.map((item) => {
              const current = item.to === "/" ? path === "/" : path.startsWith(item.to);
              return (
                <Link
                  key={item.to}
                  to={item.to}
                  aria-current={current ? "page" : undefined}
                  className={`flex items-center gap-2 rounded-md px-3 py-2 text-sm font-medium whitespace-nowrap transition ${
                    current
                      ? "bg-primary-soft text-primary shadow-sm"
                      : "text-text-muted hover:bg-surface-muted hover:text-text"
                  }`}
                >
                  <Icon name={item.icon} className="size-4" />
                  {item.label}
                </Link>
              );
            })}
          </nav>
          <div className="ml-auto flex items-center gap-3 text-sm">
            <Badge tone={connected ? "success" : "warning"}>{connected ? "Live" : "Reconnecting"}</Badge>
            <Button
              variant="ghost"
              className="!px-2"
              onClick={toggle}
              aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
              title={theme === "dark" ? "Light theme" : "Dark theme"}
            >
              <Icon name={theme === "dark" ? "sun" : "moon"} />
            </Button>
            <span className="hidden items-center gap-2 sm:flex">
              <span
                aria-hidden="true"
                className="inline-flex size-8 items-center justify-center rounded-full bg-primary-soft text-xs font-bold text-primary"
              >
                {initials(user?.full_name ?? "")}
              </span>
              <span className="text-text-muted xl:sr-only 2xl:not-sr-only">{user?.full_name}</span>
            </span>
            <Button variant="ghost" onClick={signOut}>
              <Icon name="logout" className="size-4" />
              <span className="hidden sm:inline">Sign out</span>
              <span className="sr-only sm:hidden">Sign out</span>
            </Button>
          </div>
        </div>
      </header>
      <main className="mx-auto w-full max-w-(--layout-content-max) flex-1 px-4 py-8">{children}</main>
      <footer className="mx-auto w-full max-w-(--layout-content-max) px-4 pb-6 text-xs text-text-muted">
        Alerts are hints for a person to review, not proof, and this is not a certified alarm system.
      </footer>
    </div>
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
