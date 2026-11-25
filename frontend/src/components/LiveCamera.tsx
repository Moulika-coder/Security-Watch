import { useEffect, useState } from "react";
import { api } from "../services/api";
import { Card } from "./ui";

const POLL_MS = 300;

/** Live view of one camera: annotated frames (face name tags, fall alarm) pushed by the worker. */
export default function LiveCamera({ cameraId, name }: { cameraId: number; name: string }) {
  const [src, setSrc] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;
    let current: string | null = null;

    const tick = async () => {
      try {
        const blob = await api.liveFrame(cameraId);
        if (cancelled) return;
        const next = blob ? URL.createObjectURL(blob) : null;
        if (current) URL.revokeObjectURL(current);
        current = next;
        setSrc(next);
        setError(null);
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : "Could not load the camera");
      }
      if (!cancelled) timer = window.setTimeout(tick, POLL_MS);
    };
    void tick();

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
      if (current) URL.revokeObjectURL(current);
    };
  }, [cameraId]);

  return (
    <Card>
      <h2 className="mb-3 font-medium">Live camera - {name}</h2>
      <div className="flex aspect-video items-center justify-center overflow-hidden rounded-md bg-black">
        {src ? (
          <img src={src} alt={`Live view of ${name}`} className="h-full w-full object-contain" />
        ) : (
          <p className="px-4 text-center text-sm text-gray-300">
            {error ?? "Waiting for video. Start the camera worker (python -m fg_worker run)."}
          </p>
        )}
      </div>
      <p className="mt-2 text-xs text-text-muted">
        Green box: recognised person. Orange: unknown face. Video is shown live and never saved.
      </p>
    </Card>
  );
}
