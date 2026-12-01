import { api } from "../services/api";
import { formatTime, personLabel, timeAgo, typeLabel } from "../utils/format";
import { useLoad } from "../hooks/useApi";
import { useLive } from "../services/live";
import { Link } from "../app/router";
import LiveCamera from "../components/LiveCamera";
import { Icon, type IconName, IncidentIcon } from "../components/icons";
import { Badge, Card, Empty, Loading, Notice, PageHeader, StatusBadge } from "../components/ui";

export default function Dashboard() {
  const { active, version } = useLive();
  const cameras = useLoad(() => api.cameras(), []);
  const recent = useLoad(() => api.incidents({ limit: 8 }), [version]);

  const openCount = active.filter((i) => i.status === "open").length;
  const enabled = cameras.data?.filter((camera) => camera.enabled) ?? [];

  return (
    <>
      <PageHeader title="Dashboard" subtitle="What is happening across your cameras right now." />

      <section
        className={`panel animate-rise mb-6 flex flex-wrap items-center justify-between gap-4 rounded-lg border p-6 shadow-md ${
          openCount ? "border-danger/60" : "border-success/50"
        }`}
      >
        <div className="flex items-center gap-4">
          <span
            className={`inline-flex size-14 items-center justify-center rounded-full ${
              openCount ? "bg-danger-soft text-danger" : "bg-success-soft text-success"
            }`}
          >
            <Icon name={openCount ? "alert" : "shield"} className="size-7" />
          </span>
          <div>
            <h2 className="!text-xl font-bold">
              {openCount
                ? `${openCount} incident${openCount === 1 ? "" : "s"} waiting for review`
                : "Nothing waiting for review"}
            </h2>
            <p className="text-sm text-text-muted">
              {openCount ? "Check the clip and acknowledge each one." : "New alerts will appear here as they arrive."}
            </p>
          </div>
        </div>
        <Link
          to="/incidents"
          className="inline-flex items-center gap-2 rounded-md bg-linear-to-r from-primary to-accent px-4 py-2.5 text-sm font-semibold text-primary-contrast shadow-md transition hover:brightness-110"
        >
          View incidents <Icon name="arrow" className="size-4" />
        </Link>
      </section>

      <div className="mb-6 grid gap-4 sm:grid-cols-3">
        <Stat label="Need attention" value={openCount} icon="bell" tone={openCount ? "danger" : "success"} />
        <Stat label="Being handled" value={active.length - openCount} icon="activity" tone="warning" />
        <Stat label="Cameras" value={cameras.data?.length ?? 0} icon="camera" tone="primary" />
      </div>

      <div className="mb-6 grid gap-6 lg:grid-cols-2">
        {enabled.map((camera) => (
          <LiveCamera key={camera.id} cameraId={camera.id} name={camera.name} />
        ))}
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <h2 className="mb-3 font-semibold">Recent incidents</h2>
          {recent.error && <Notice>{recent.error}</Notice>}
          {recent.loading && !recent.data ? (
            <Loading />
          ) : recent.data?.items.length ? (
            <ul className="divide-y divide-border">
              {recent.data.items.map((incident) => (
                <li key={incident.id}>
                  <Link
                    to={`/incidents/${incident.id}`}
                    className="-mx-2 flex items-center gap-4 rounded-md px-2 py-3 transition hover:bg-surface-muted"
                  >
                    <IncidentIcon type={incident.type} />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate font-semibold">
                        {typeLabel(incident.type)} - {incident.camera_name}
                      </span>
                      <span className="block truncate text-sm text-text-muted">
                        {personLabel(incident.person_name)} - {formatTime(incident.detected_at)} (
                        {timeAgo(incident.detected_at)})
                      </span>
                    </span>
                    <StatusBadge status={incident.status} />
                  </Link>
                </li>
              ))}
            </ul>
          ) : (
            <Empty>No incidents yet.</Empty>
          )}
        </Card>

        <Card>
          <h2 className="mb-3 font-semibold">Cameras</h2>
          {cameras.error && <Notice>{cameras.error}</Notice>}
          {cameras.data?.length ? (
            <ul className="space-y-3">
              {cameras.data.map((camera) => (
                <li key={camera.id} className="flex items-center gap-3">
                  <span className="inline-flex size-10 items-center justify-center rounded-md bg-primary-soft text-primary">
                    <Icon name={camera.mode === "home" ? "home" : "camera"} />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-semibold">{camera.name}</span>
                    <span className="block truncate text-sm text-text-muted">
                      {camera.mode === "home" ? "Home security" : "Shop"} - {camera.location || camera.source_hint}
                    </span>
                  </span>
                  <Badge tone={camera.enabled ? "success" : "neutral"}>{camera.enabled ? "Enabled" : "Disabled"}</Badge>
                </li>
              ))}
            </ul>
          ) : (
            !cameras.loading && <Empty>No cameras added yet.</Empty>
          )}
          <p className="mt-4 text-xs text-text-muted">
            Whether the detector is running is not shown here: the worker does not report a heartbeat yet.
          </p>
        </Card>
      </div>
    </>
  );
}

function Stat({
  label,
  value,
  icon,
  tone,
}: {
  label: string;
  value: number;
  icon: IconName;
  tone: "danger" | "warning" | "success" | "primary";
}) {
  const style = {
    danger: "bg-danger-soft text-danger",
    warning: "bg-warning-soft text-warning",
    success: "bg-success-soft text-success",
    primary: "bg-primary-soft text-primary",
  }[tone];
  return (
    <Card className="flex items-center justify-between gap-3 transition hover:border-primary/50">
      <div>
        <p className="text-sm text-text-muted">{label}</p>
        <p className="mt-1 text-4xl font-bold tabular-nums">{value}</p>
      </div>
      <span className={`inline-flex size-12 items-center justify-center rounded-md ${style}`}>
        <Icon name={icon} className="size-6" />
      </span>
    </Card>
  );
}
