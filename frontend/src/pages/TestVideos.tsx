import { type FormEvent, useEffect, useRef, useState } from "react";
import { type CameraMode, type VideoJob, api } from "../services/api";
import { formatDuration, formatTime, secondsBetween } from "../utils/format";
import { useAction, useLoad } from "../hooks/useApi";
import { Link } from "../app/router";
import { Badge, Button, Card, Empty, Loading, Notice, PageHeader, Select } from "../components/ui";

const POLL_MS = 2000;

/** How long the upload and the analysis of one video took. */
function JobTiming({ job }: { job: VideoJob }) {
  const finished = job.status === "done" || job.status === "failed";
  const rows: [string, string][] = [];
  if (job.upload_seconds !== null && job.upload_seconds !== undefined) {
    rows.push(["Upload", formatDuration(job.upload_seconds)]);
  } else {
    rows.push(["Upload", "not recorded"]);
  }
  if (job.status === "queued") {
    rows.push(["Waiting in queue", formatDuration(secondsBetween(job.created_at, null))]);
  } else if (job.started_at) {
    const waited = secondsBetween(job.created_at, job.started_at);
    if (waited >= 1) rows.push(["Waited in queue", formatDuration(waited)]);
    const analysed = formatDuration(secondsBetween(job.started_at, job.finished_at));
    rows.push(finished ? ["Analysis", analysed] : ["Analysing for", analysed]);
  } else if (finished) {
    rows.push(["Analysis", "not recorded"]);
  }
  if (finished && job.finished_at) {
    const total = (job.upload_seconds ?? 0) + secondsBetween(job.created_at, job.finished_at);
    rows.push([job.upload_seconds == null ? "Upload finished to result" : "Total", formatDuration(total)]);
  }
  return (
    <dl className="flex flex-wrap gap-x-6 gap-y-1 text-sm">
      {rows.map(([label, value]) => (
        <div key={label} className="flex gap-1">
          <dt className="text-text-muted">{label}:</dt>
          <dd className="font-medium tabular-nums">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function JobResult({ job }: { job: VideoJob }) {
  if (job.status === "failed") return <Notice>Analysis failed: {job.error || "unknown error"}</Notice>;
  if (job.status !== "done") {
    return (
      <div>
        <div className="h-2 overflow-hidden rounded-full bg-surface-muted" role="progressbar" aria-valuenow={job.progress}>
          <div className="h-full bg-primary transition-all" style={{ width: `${job.status === "queued" ? 0 : job.progress}%` }} />
        </div>
        <p className="mt-1 text-sm text-text-muted">
          {job.status === "queued" ? "Waiting for its turn..." : `Analysing... ${job.progress}%`}
        </p>
      </div>
    );
  }
  if (job.incident_ids.length === 0) {
    return <Notice tone="success">Analysis finished. No security incidents or falls were detected in this video.</Notice>;
  }
  return (
    <div role="alert" className="rounded-md border-2 border-danger bg-danger-soft p-3 text-danger">
      <p className="font-bold">
        ALARM - {job.incident_ids.length} incident{job.incident_ids.length === 1 ? "" : "s"} detected in this video
      </p>
      <ul className="mt-1 flex flex-wrap gap-x-4 text-sm">
        {job.incident_ids.map((id) => (
          <li key={id}>
            <Link to={`/incidents/${id}`} className="underline">
              Incident #{id}
            </Link>
          </li>
        ))}
      </ul>
      <p className="mt-1 text-xs">Each incident has a snapshot, the video clip and the time in the video. Alerts were emailed if email is set up.</p>
    </div>
  );
}

export default function TestVideos() {
  const jobs = useLoad(() => api.videoJobs(), []);
  const { busy, error, run } = useAction();
  const input = useRef<HTMLInputElement>(null);
  const [mode, setMode] = useState<CameraMode>("shop");
  const active = jobs.data?.some((j) => j.status === "queued" || j.status === "running") ?? false;

  useEffect(() => {
    if (!active) return;
    const timer = window.setInterval(jobs.reload, POLL_MS);
    return () => window.clearInterval(timer);
  }, [active, jobs.reload]);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const file = input.current?.files?.[0];
    if (!file) return;
    void run(async () => {
      await api.uploadVideo(file, mode);
      if (input.current) input.current.value = "";
      jobs.reload();
    });
  };

  return (
    <>
      <PageHeader title="Test videos" subtitle="Upload footage and let the detectors review it." />
      <Card className="mb-6">
        <h2 className="mb-1 font-medium">Upload a video to analyse</h2>
        <p className="mb-3 text-sm text-text-muted">
          The detector watches the video for falls and for theft (shop) or an unknown person leaving with things (home). Each
          find is an incident with a clip; one email is sent per video. Analysis takes much longer than the video itself.
        </p>
        <form onSubmit={submit} className="flex flex-wrap items-center gap-3">
          <input ref={input} type="file" required accept="video/*,.mkv" className="text-sm" />
          <label className="flex items-center gap-2 text-sm whitespace-nowrap">
            Analyse as
            <Select value={mode} onChange={(e) => setMode(e.target.value as CameraMode)}>
              <option value="shop">Shop theft</option>
              <option value="home">Home security</option>
            </Select>
          </label>
          <Button type="submit" variant="primary" disabled={busy}>
            {busy ? "Uploading..." : "Upload and analyse"}
          </Button>
        </form>
        {error && (
          <div className="mt-3">
            <Notice>{error}</Notice>
          </div>
        )}
      </Card>

      <Card>
        <h2 className="mb-3 font-medium">Results</h2>
        {jobs.error && <Notice>{jobs.error}</Notice>}
        {jobs.loading && !jobs.data ? (
          <Loading />
        ) : jobs.data?.length ? (
          <ul className="divide-y divide-border">
            {jobs.data.map((job) => (
              <li key={job.id} className="space-y-2 py-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <p className="font-medium">{job.filename}</p>
                    <p className="text-sm text-text-muted">{job.mode === "home" ? "Home security" : "Shop theft"} - uploaded {formatTime(job.created_at)}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <Badge tone={job.status === "done" ? "success" : job.status === "failed" ? "danger" : "warning"}>
                      {job.status}
                    </Badge>
                    <Button
                      variant="ghost"
                      onClick={() =>
                        window.confirm(`Delete ${job.filename}? Incidents it raised are kept.`) &&
                        void run(async () => {
                          await api.deleteVideoJob(job.id);
                          jobs.reload();
                        })
                      }
                    >
                      Delete
                    </Button>
                  </div>
                </div>
                <JobTiming job={job} />
                <JobResult job={job} />
              </li>
            ))}
          </ul>
        ) : (
          <Empty>No videos uploaded yet.</Empty>
        )}
      </Card>
    </>
  );
}
