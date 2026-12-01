import { useEffect, useState } from "react";
import { type Incident, api } from "../services/api";
import { formatTime, personLabel, typeLabel } from "../utils/format";
import { useAction, useLoad } from "../hooks/useApi";
import { useLive } from "../services/live";
import { Link } from "../app/router";
import { Badge, Button, Card, Empty, Field, Loading, Notice, PageHeader, StatusBadge, Textarea } from "../components/ui";

function Snapshot({ id }: { id: number }) {
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let objectUrl: string | null = null;
    let current = true;
    api
      .snapshot(id)
      .then((blob) => {
        if (!current) return;
        objectUrl = URL.createObjectURL(blob);
        setUrl(objectUrl);
      })
      .catch(() => current && setFailed(true));
    return () => {
      current = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [id]);

  if (failed) return <Empty>Snapshot unavailable.</Empty>;
  if (!url) return <Loading />;
  return <img src={url} alt="Camera frame when the incident was detected" className="w-full rounded-md" />;
}

function Clip({ id }: { id: number }) {
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let objectUrl: string | null = null;
    let current = true;
    api
      .clip(id)
      .then((blob) => {
        if (!current) return;
        objectUrl = URL.createObjectURL(blob);
        setUrl(objectUrl);
      })
      .catch(() => current && setFailed(true));
    return () => {
      current = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [id]);

  if (failed) return <Empty>Video unavailable.</Empty>;
  if (!url) return <Loading />;
  return <video src={url} controls className="w-full rounded-md bg-black" />;
}

const NOTE_TONE: Record<string, "success" | "danger" | "neutral"> = {
  sent: "success",
  failed: "danger",
  skipped: "neutral",
};

export default function IncidentDetail({ id }: { id: number }) {
  const live = useLive();
  const incident = useLoad(() => api.incident(id), [id, live.version]);
  const notifications = useLoad(() => api.notifications(id), [id, live.version]);
  const { busy, error, run } = useAction();
  const [notes, setNotes] = useState("");

  const act = (current: Incident, action: "acknowledge" | "resolve" | "false-alarm") =>
    run(async () => {
      const updated = await api.act(current.id, action, notes.trim());
      live.apply(updated);
      incident.reload();
    });

  if (incident.loading && !incident.data) return <Loading />;
  if (!incident.data) return <Notice>{incident.error ?? "Incident not found"}</Notice>;
  const data = incident.data;
  const finished = data.status === "resolved" || data.status === "false_alarm";

  return (
    <>
      <p className="mb-2 text-sm">
        <Link to="/incidents" className="text-primary underline">
          All incidents
        </Link>
      </p>
      <PageHeader title={`Incident #${data.id}`} actions={<StatusBadge status={data.status} />} />

      <div className="grid gap-6 lg:grid-cols-2">
        <div className="space-y-6">
          <Card>{data.has_snapshot ? <Snapshot id={data.id} /> : <Empty>No snapshot saved.</Empty>}</Card>
          <Card>
            <h2 className="mb-3 font-medium">Recording</h2>
            {data.has_clip ? (
              <Clip id={data.id} />
            ) : (
              <Empty>No video yet. It is saved a few seconds after the incident.</Empty>
            )}
          </Card>
        </div>

        <div className="space-y-6">
          <Card>
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
              <dt className="text-text-muted">Type</dt>
              <dd>
                {typeLabel(data.type)}
                {data.type === "intrusion" && (
                  <span className="block text-text-muted">
                    Not matched to any enrolled household member. It could be someone whose face was not seen.
                  </span>
                )}
                {data.type === "theft" && (
                  <span className="block text-text-muted">
                    Suspicious hand-to-waist behaviour, not proof of theft. Please review.
                  </span>
                )}
              </dd>
              <dt className="text-text-muted">Camera</dt>
              <dd>{data.camera_name}</dd>
              <dt className="text-text-muted">Detected</dt>
              <dd>{formatTime(data.detected_at)}</dd>
              <dt className="text-text-muted">Person</dt>
              <dd>
                {personLabel(data.person_name)}
                {data.person_unknown && (
                  <Badge tone="danger">Unidentified</Badge>
                )}
              </dd>
              {data.details && (
                <>
                  <dt className="text-text-muted">Details</dt>
                  <dd>{data.details}</dd>
                </>
              )}
              <dt className="text-text-muted">Acknowledged</dt>
              <dd>{formatTime(data.acknowledged_at)}</dd>
              <dt className="text-text-muted">Closed</dt>
              <dd>{formatTime(data.resolved_at)}</dd>
              {data.notes && (
                <>
                  <dt className="text-text-muted">Notes</dt>
                  <dd>{data.notes}</dd>
                </>
              )}
            </dl>
          </Card>

          {!finished && (
            <Card className="space-y-3">
              <Field label="Notes (optional)">
                <Textarea rows={2} maxLength={1000} value={notes} onChange={(e) => setNotes(e.target.value)} />
              </Field>
              {error && <Notice>{error}</Notice>}
              <div className="flex flex-wrap gap-2">
                {data.status === "open" && (
                  <Button variant="danger" disabled={busy} onClick={() => act(data, "acknowledge")}>
                    Acknowledge
                  </Button>
                )}
                <Button variant="primary" disabled={busy} onClick={() => act(data, "resolve")}>
                  Resolve
                </Button>
                <Button disabled={busy} onClick={() => act(data, "false-alarm")}>
                  Mark false alarm
                </Button>
              </div>
            </Card>
          )}

          <Card>
            <h2 className="mb-3 font-medium">Email alerts</h2>
            {notifications.data?.length ? (
              <ul className="space-y-2 text-sm">
                {notifications.data.map((n) => (
                  <li key={n.id} className="flex flex-wrap items-center gap-2">
                    <Badge tone={NOTE_TONE[n.status] ?? "neutral"}>{n.status}</Badge>
                    <span>
                      {n.kind === "escalation" ? "Reminder" : "Alert"} to {n.recipients} recipient
                      {n.recipients === 1 ? "" : "s"} - {formatTime(n.created_at)}
                    </span>
                    {n.error && <span className="w-full text-text-muted">{n.error}</span>}
                  </li>
                ))}
              </ul>
            ) : (
              <Empty>No email attempts recorded.</Empty>
            )}
          </Card>
        </div>
      </div>
    </>
  );
}
