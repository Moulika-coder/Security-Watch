import { type FormEvent, useState } from "react";
import { type Camera, type CameraInput, type CameraTestResult, api } from "../services/api";
import ExitZoneEditor from "../components/ExitZoneEditor";
import { useAuth } from "../context/auth";
import { useAction, useLoad } from "../hooks/useApi";
import { Badge, Button, Card, Empty, Field, Input, Loading, Notice, PageHeader, Select } from "../components/ui";

const DEFAULTS: CameraInput = {
  name: "",
  location: "",
  enabled: true,
  mode: "shop",
  sensitivity: 5,
  fall_hold_seconds: 3,
  source: "",
};

function CameraForm({
  initial,
  editing,
  onSaved,
  onCancel,
}: {
  initial: CameraInput;
  editing: Camera | null;
  onSaved: () => void;
  onCancel?: () => void;
}) {
  const [form, setForm] = useState(initial);
  const { busy, error, run } = useAction();
  const set = <K extends keyof CameraInput>(key: K, value: CameraInput[K]) =>
    setForm((f) => ({ ...f, [key]: value }));

  const submit = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => {
      const { source, ...rest } = form;
      if (editing) await api.updateCamera(editing.id, source?.trim() ? { ...rest, source: source.trim() } : rest);
      else await api.createCamera({ ...rest, source: (source ?? "").trim() });
      if (!editing) setForm(DEFAULTS);
      onSaved();
    });
  };

  return (
    <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
      <Field label="Name">
        <Input required maxLength={80} value={form.name} onChange={(e) => set("name", e.target.value)} />
      </Field>
      <Field label="Location (optional)">
        <Input maxLength={120} value={form.location} onChange={(e) => set("location", e.target.value)} />
      </Field>
      <Field
        label={editing ? "New source (leave blank to keep)" : "Source"}
        hint="0 for the laptop webcam, or an rtsp:// address. Stored encrypted."
      >
        <Input
          required={!editing}
          maxLength={500}
          value={form.source ?? ""}
          onChange={(e) => set("source", e.target.value)}
        />
      </Field>
      <Field
        label="Use"
        hint="Home security alerts on unrecognised people at night or with covered faces, or leaving with things. Enrol family members under People."
      >
        <Select value={form.mode} onChange={(e) => set("mode", e.target.value as CameraInput["mode"])}>
          <option value="shop">Shop (theft)</option>
          <option value="home">Home security</option>
        </Select>
      </Field>
      <Field label={`Sensitivity: ${form.sensitivity}`} hint="Higher catches more falls but raises more false alarms.">
        <input
          type="range"
          min={1}
          max={10}
          value={form.sensitivity}
          onChange={(e) => set("sensitivity", Number(e.target.value))}
          className="w-full"
        />
      </Field>
      <Field label="Seconds on the floor before alarming" hint="1-30">
        <Input
          type="number"
          min={1}
          max={30}
          step={0.5}
          value={form.fall_hold_seconds}
          onChange={(e) => set("fall_hold_seconds", Number(e.target.value))}
        />
      </Field>
      <label className="flex items-center gap-2 self-end pb-2 text-sm">
        <input type="checkbox" checked={form.enabled} onChange={(e) => set("enabled", e.target.checked)} />
        Enabled
      </label>
      {error && (
        <div className="sm:col-span-2">
          <Notice>{error}</Notice>
        </div>
      )}
      <div className="flex gap-2 sm:col-span-2">
        <Button type="submit" variant="primary" disabled={busy}>
          {editing ? "Save changes" : "Add camera"}
        </Button>
        {onCancel && (
          <Button variant="ghost" onClick={onCancel}>
            Cancel
          </Button>
        )}
      </div>
    </form>
  );
}

function CameraRow({ camera, onChange }: { camera: Camera; onChange: () => void }) {
  const [editing, setEditing] = useState(false);
  const [test, setTest] = useState<CameraTestResult | null>(null);
  const { busy, error, run } = useAction();

  return (
    <li className="py-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="font-medium">
            {camera.name} <span className="text-sm text-text-muted">#{camera.id}</span>
          </p>
          <p className="text-sm text-text-muted">
            {camera.mode === "home" ? "Home security" : "Shop"} - {camera.location || "No location"} -{" "}
            {camera.source_hint} - sensitivity {camera.sensitivity} -{" "}
            {camera.fall_hold_seconds}s
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={camera.enabled ? "success" : "neutral"}>{camera.enabled ? "Enabled" : "Disabled"}</Badge>
          <Button
            disabled={busy}
            onClick={() => run(async () => setTest(await api.testCamera(camera.id)))}
          >
            Test
          </Button>
          <Button onClick={() => setEditing((v) => !v)}>{editing ? "Close" : "Edit"}</Button>
          <Button
            variant="danger"
            disabled={busy}
            onClick={() =>
              window.confirm(`Delete camera ${camera.name}? Its past incidents are kept.`) &&
              void run(async () => {
                await api.deleteCamera(camera.id);
                onChange();
              })
            }
          >
            Delete
          </Button>
        </div>
      </div>
      <div className="mt-2 space-y-2">
        {error && <Notice>{error}</Notice>}
        {test && (
          <Notice tone={test.ok ? "success" : "danger"}>
            {test.message}
            {test.ok && test.width && ` (${test.width}x${test.height})`}
          </Notice>
        )}
      </div>
      {editing && (
        <div className="mt-4">
          <CameraForm
            initial={{ ...camera, source: "" }}
            editing={camera}
            onSaved={() => {
              setEditing(false);
              onChange();
            }}
            onCancel={() => setEditing(false)}
          />
          <p className="mt-2 text-xs text-text-muted">The detector reads these settings when it starts; restart it after changes.</p>
          <ExitZoneEditor camera={camera} onSaved={onChange} field="exit_zone" />
          {camera.mode === "shop" && <ExitZoneEditor camera={camera} onSaved={onChange} field="checkout_zone" />}
        </div>
      )}
    </li>
  );
}

export default function Cameras() {
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";
  const cameras = useLoad(() => api.cameras(), []);

  return (
    <>
      <PageHeader title="Cameras" subtitle="Where to watch, what to look for, and the exit area." />
      {isAdmin && (
        <Card className="mb-6">
          <h2 className="mb-3 font-medium">Add a camera</h2>
          <CameraForm initial={DEFAULTS} editing={null} onSaved={cameras.reload} />
        </Card>
      )}
      <Card>
        {cameras.error && <Notice>{cameras.error}</Notice>}
        {cameras.loading && !cameras.data ? (
          <Loading />
        ) : cameras.data?.length ? (
          <ul className="divide-y divide-border">
            {cameras.data.map((camera) =>
              isAdmin ? (
                <CameraRow key={camera.id} camera={camera} onChange={cameras.reload} />
              ) : (
                <li key={camera.id} className="py-3">
                  <p className="font-medium">{camera.name}</p>
                  <p className="text-sm text-text-muted">{camera.location || camera.source_hint}</p>
                </li>
              ),
            )}
          </ul>
        ) : (
          <Empty>No cameras added yet.</Empty>
        )}
      </Card>
    </>
  );
}
