import { type FormEvent, useEffect, useRef, useState } from "react";
import { type EnrollResult, type Person, api } from "../services/api";
import { useAuth } from "../context/auth";
import { formatTime } from "../utils/format";
import { useAction, useLoad } from "../hooks/useApi";
import { Badge, Button, Card, Empty, Field, Input, Loading, Notice, PageHeader } from "../components/ui";

const MAX_PHOTOS = 10;
const JPEG_QUALITY = 0.9;

interface Shot {
  blob: Blob;
  preview: string;
}

/** Webcam capture. Photos stay in this browser tab's memory and are discarded after upload. */
function CapturePanel({ person, onDone }: { person: Person; onDone: () => void }) {
  const video = useRef<HTMLVideoElement>(null);
  const [shots, setShots] = useState<Shot[]>([]);
  const [ready, setReady] = useState(false);
  const [cameraError, setCameraError] = useState<string | null>(null);
  const [result, setResult] = useState<EnrollResult | null>(null);
  const { busy, error, run } = useAction();
  const shotsRef = useRef<Shot[]>([]);
  shotsRef.current = shots;

  useEffect(() => {
    let stream: MediaStream | null = null;
    let current = true;
    navigator.mediaDevices
      ?.getUserMedia({ video: { facingMode: "user" } })
      .then((s) => {
        if (!current) return s.getTracks().forEach((t) => t.stop());
        stream = s;
        if (video.current) video.current.srcObject = s;
      })
      .catch(() => current && setCameraError("Could not open the camera. Allow access, or upload files."));
    if (!navigator.mediaDevices) setCameraError("This browser cannot open the camera here. Upload files instead.");
    return () => {
      current = false;
      stream?.getTracks().forEach((t) => t.stop());
      shotsRef.current.forEach((s) => URL.revokeObjectURL(s.preview));
    };
  }, []);

  const add = (blob: Blob) =>
    setShots((list) =>
      list.length >= MAX_PHOTOS ? list : [...list, { blob, preview: URL.createObjectURL(blob) }],
    );

  const capture = () => {
    const el = video.current;
    if (!el || !el.videoWidth) return;
    const canvas = document.createElement("canvas");
    canvas.width = el.videoWidth;
    canvas.height = el.videoHeight;
    canvas.getContext("2d")?.drawImage(el, 0, 0);
    canvas.toBlob((blob) => blob && add(blob), "image/jpeg", JPEG_QUALITY);
  };

  const remove = (index: number) =>
    setShots((list) => {
      URL.revokeObjectURL(list[index].preview);
      return list.filter((_, i) => i !== index);
    });

  const upload = () =>
    run(async () => {
      setResult(await api.enrollFaces(person.id, shots.map((s) => s.blob)));
      shots.forEach((s) => URL.revokeObjectURL(s.preview));
      setShots([]);
    });

  return (
    <div className="mt-4 space-y-4 rounded-md border border-border bg-surface-muted p-4">
      <p className="text-sm">
        Add 3-5 photos of <strong>{person.name}</strong> facing the camera, from slightly different angles. Photos
        are used once to compute a face vector and are not saved.
      </p>
      {cameraError ? (
        <Notice tone="warning">{cameraError}</Notice>
      ) : (
        <video
          ref={video}
          autoPlay
          playsInline
          muted
          onLoadedData={() => setReady(true)}
          className="w-full max-w-md rounded-md bg-surface" />
      )}
      <div className="flex flex-wrap gap-2">
        {!cameraError && (
          <Button variant="primary" onClick={capture} disabled={!ready || shots.length >= MAX_PHOTOS}>
            Take photo
          </Button>
        )}
        <label className="inline-flex min-h-(--layout-control-height) cursor-pointer items-center rounded-md border border-border bg-surface px-4 text-sm font-medium hover:bg-surface-muted">
          Upload files
          <input
            type="file"
            accept="image/jpeg,image/png"
            multiple
            className="sr-only"
            onChange={(e) => {
              Array.from(e.target.files ?? []).forEach(add);
              e.target.value = "";
            }}
          />
        </label>
      </div>
      {shots.length > 0 && (
        <ul className="flex flex-wrap gap-2">
          {shots.map((shot, i) => (
            <li key={shot.preview} className="relative">
              <img src={shot.preview} alt={`Photo ${i + 1}`} className="h-20 rounded-md" />
              <button
                type="button"
                aria-label={`Remove photo ${i + 1}`}
                onClick={() => remove(i)}
                className="absolute top-1 right-1 rounded-full bg-surface px-2 text-xs text-danger shadow-sm"
              >
                x
              </button>
            </li>
          ))}
        </ul>
      )}
      {error && <Notice>{error}</Notice>}
      {result && (
        <Notice tone={result.accepted ? "success" : "warning"}>
          {result.accepted} accepted, {result.rejected.length} rejected. {result.sample_count} samples stored.
          {result.rejected.map((r) => ` ${r.filename}: ${r.reason}.`).join("")}
        </Notice>
      )}
      <div className="flex gap-2">
        <Button variant="primary" disabled={busy || shots.length === 0} onClick={upload}>
          {busy ? "Uploading..." : `Save ${shots.length || ""} photo${shots.length === 1 ? "" : "s"}`}
        </Button>
        <Button variant="ghost" onClick={onDone}>
          Close
        </Button>
      </div>
    </div>
  );
}

function PersonRow({ person, isAdmin, onChange }: { person: Person; isAdmin: boolean; onChange: () => void }) {
  const [capturing, setCapturing] = useState(false);
  const { busy, error, run } = useAction();

  const act = (fn: () => Promise<unknown>) =>
    run(async () => {
      await fn();
      onChange();
    });

  return (
    <li className="py-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="font-medium">{person.name}</p>
          <p className="text-sm text-text-muted">
            {person.sample_count} face sample{person.sample_count === 1 ? "" : "s"}
            {person.consent_at && ` - consent recorded ${formatTime(person.consent_at)}`}
            {person.notes && ` - ${person.notes}`}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={person.consent ? "success" : "warning"}>
            {person.consent ? "Consent given" : "No consent"}
          </Badge>
          {isAdmin && (
            <>
              {person.consent && (
                <Button disabled={busy} onClick={() => setCapturing((v) => !v)}>
                  Add photos
                </Button>
              )}
              <Button
                disabled={busy}
                onClick={() => {
                  const message = person.consent
                    ? `Withdraw consent for ${person.name}? Their face data will be erased and their name removed from past incidents.`
                    : null;
                  if (message && !window.confirm(message)) return;
                  setCapturing(false);
                  void act(() => api.updatePerson(person.id, { consent: !person.consent }));
                }}
              >
                {person.consent ? "Withdraw consent" : "Record consent"}
              </Button>
              {person.sample_count > 0 && (
                <Button
                  disabled={busy}
                  onClick={() =>
                    window.confirm(`Erase all face data for ${person.name}?`) &&
                    void act(() => api.clearFaces(person.id))
                  }
                >
                  Erase faces
                </Button>
              )}
              <Button
                variant="danger"
                disabled={busy}
                onClick={() =>
                  window.confirm(`Delete ${person.name}? Face data is erased and the name is removed from past incidents.`) &&
                  void act(() => api.deletePerson(person.id))
                }
              >
                Delete
              </Button>
            </>
          )}
        </div>
      </div>
      {error && (
        <div className="mt-2">
          <Notice>{error}</Notice>
        </div>
      )}
      {capturing && (
        <CapturePanel
          person={person}
          onDone={() => {
            setCapturing(false);
            onChange();
          }}
        />
      )}
    </li>
  );
}

function AddPerson({ onAdded }: { onAdded: () => void }) {
  const [name, setName] = useState("");
  const [notes, setNotes] = useState("");
  const [consent, setConsent] = useState(false);
  const { busy, error, run } = useAction();

  const submit = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => {
      await api.createPerson({ name: name.trim(), notes: notes.trim(), consent });
      setName("");
      setNotes("");
      setConsent(false);
      onAdded();
    });
  };

  return (
    <Card className="mb-6">
      <h2 className="mb-3 font-medium">Add a person</h2>
      <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
        <Field label="Name">
          <Input required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label="Notes (optional)">
          <Input maxLength={300} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
        <label className="flex items-start gap-2 text-sm sm:col-span-2">
          <input
            type="checkbox"
            checked={consent}
            onChange={(e) => setConsent(e.target.checked)}
            className="mt-1"
          />
          <span>This person has agreed to have their face recognised by this system. Consent is required to add face data.</span>
        </label>
        {error && (
          <div className="sm:col-span-2">
            <Notice>{error}</Notice>
          </div>
        )}
        <div className="sm:col-span-2">
          <Button type="submit" variant="primary" disabled={busy || !name.trim()}>
            Add person
          </Button>
        </div>
      </form>
    </Card>
  );
}

export default function People() {
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";
  const people = useLoad(() => api.people(), []);

  return (
    <>
      <PageHeader title="People" subtitle="Household members and staff the system should recognise." />
      {isAdmin && <AddPerson onAdded={people.reload} />}
      <Card>
        {people.error && <Notice>{people.error}</Notice>}
        {people.loading && !people.data ? (
          <Loading />
        ) : people.data?.length ? (
          <ul className="divide-y divide-border">
            {people.data.map((person) => (
              <PersonRow key={person.id} person={person} isAdmin={isAdmin} onChange={people.reload} />
            ))}
          </ul>
        ) : (
          <Empty>No one is enrolled. Without enrolled people every alert says "Unknown person".</Empty>
        )}
      </Card>
    </>
  );
}
