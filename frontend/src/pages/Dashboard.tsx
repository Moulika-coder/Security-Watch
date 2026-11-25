import { api } from "../services/api";
import { formatTime, personLabel, typeLabel } from "../utils/format";
import { useLoad } from "../hooks/useApi";
import { useLive } from "../services/live";
import { Link } from "../app/router";
import LiveCamera from "../components/LiveCamera";
import { Badge, Card, Empty, Loading, Notice, PageHeader, StatusBadge } from "../components/ui";

export default function Dashboard() {
  const { active, version } = useLive();
  const cameras = useLoad(() => api.cameras(), []);
  const recent = useLoad(() => api.incidents({ limit: 8 }), [version]);

  const openCount = active.filter((i) => i.status === "open").length;

  return (
    <>
      <PageHeader title="Dashboard" />
      <div className="mb-6 grid gap-4 sm:grid-cols-3">
        <Stat label="Need attention" value={openCount} tone={openCount ? "danger" : "success"} />
        <Stat label="Being handled" value={active.length - openCount} tone="warning" />
        <Stat label="Cameras" value={cameras.data?.length ?? 0} tone="primary" />
      </div>

      <div className="mb-6 grid gap-6 lg:grid-cols-2">
        {cameras.data
          ?.filter((camera) => camera.enabled)
          .map((camera) => (
            <LiveCamera key={camera.id} cameraId={camera.id} name={camera.name} />
          ))}
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <h2 className="mb-3 font-medium">Recent incidents</h2>
          {recent.error && <Notice>{recent.error}</Notice>}
          {recent.loading && !recent.data ? (
            <Loading />
          ) : recent.data?.items.length ? (
            <ul className="divide-y divide-border">
              {recent.data.items.map((incident) => (
                <li key={incident.id}>
                  <Link
                    to={`/incidents/${incident.id}`}
                    className="flex flex-wrap items-center justify-between gap-2 py-3 hover:bg-surface-muted"
                  >
                    <span>
                      <span className="block font-medium">
                        {typeLabel(incident.type)} - {incident.camera_name}
                      </span>
                      <span className="block text-sm text-text-muted">
                        {personLabel(incident.person_name)} - {formatTime(incident.detected_at)}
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
          <h2 className="mb-3 font-medium">Cameras</h2>
          {cameras.error && <Notice>{cameras.error}</Notice>}
          {cameras.data?.length ? (
            <ul className="space-y-3">
              {cameras.data.map((camera) => (
                <li key={camera.id} className="flex items-center justify-between gap-2">
                  <span>
                    <span className="block font-medium">{camera.name}</span>
                    <span className="block text-sm text-text-muted">
                      {camera.location || camera.source_hint}
                    </span>
                  </span>
                  <Badge tone={camera.enabled ? "success" : "neutral"}>
                    {camera.enabled ? "Enabled" : "Disabled"}
                  </Badge>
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
  tone,
}: {
  label: string;
  value: number;
  tone: "danger" | "warning" | "success" | "primary";
}) {
  const color = {
    danger: "text-danger",
    warning: "text-warning",
    success: "text-success",
    primary: "text-primary",
  }[tone];
  return (
    <Card>
      <p className="text-sm text-text-muted">{label}</p>
      <p className={`text-2xl font-bold ${color}`}>{value}</p>
    </Card>
  );
}
