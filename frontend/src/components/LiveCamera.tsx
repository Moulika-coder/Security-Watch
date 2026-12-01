import { useEffect, useState } from "react";
import { api } from "../services/api";
import { Badge, Card } from "./ui";
import { Icon } from "./icons";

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
      <div className="mb-3 flex items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 font-semibold">
          <Icon name="camera" className="size-5 text-primary" />
          Live camera - {name}
        </h2>
        <Badge tone={src ? "success" : "neutral"}>{src ? "On air" : "Off"}</Badge>
      </div>
      <div className="flex aspect-video items-center justify-center overflow-hidden rounded-md border border-border bg-black bg-[radial-gradient(circle_at_center,#152542_0%,#03060d_70%)]">
        {src ? (
          <img src={src} alt={`Live view of ${name}`} className="h-full w-full object-contain" />
        ) : (
          <div className="flex flex-col items-center gap-3 px-4 text-center text-sm text-gray-300">
            <Icon name="video" className="size-9 text-gray-500" />
            <p>{error ?? "Camera is off. Video appears here when the camera worker is running."}</p>
          </div>
        )}
      </div>
      <p className="mt-2 text-xs text-text-muted">
        Green box: recognised person. Orange: unknown face. Video is shown live and never saved.
      </p>
    </Card>
  );
}
