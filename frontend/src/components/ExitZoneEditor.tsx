import { type PointerEvent, useCallback, useEffect, useRef, useState } from "react";
import { type Camera, api } from "../services/api";
import { Button, Notice } from "./ui";
import { useAction } from "../hooks/useApi";

type Rect = { x1: number; y1: number; x2: number; y2: number };

function parseZone(zone: string | null): Rect | null {
  if (!zone) return null;
  const [x1, y1, x2, y2] = zone.split(",").map(Number);
  return [x1, y1, x2, y2].every(Number.isFinite) ? { x1, y1, x2, y2 } : null;
}

const clamp = (n: number) => Math.min(1, Math.max(0, n));

/** Drag a rectangle over the live picture to mark the door/exit area for theft detection. */
export default function ExitZoneEditor({ camera, onSaved }: { camera: Camera; onSaved: () => void }) {
  const [src, setSrc] = useState<string | null>(null);
  const [rect, setRect] = useState<Rect | null>(parseZone(camera.exit_zone));
  const [start, setStart] = useState<{ x: number; y: number } | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const urlRef = useRef<string | null>(null);
  const { busy, error, run } = useAction();

  const refresh = useCallback(async () => {
    const blob = await api.liveFrame(camera.id).catch(() => null);
    if (urlRef.current) URL.revokeObjectURL(urlRef.current);
    urlRef.current = blob ? URL.createObjectURL(blob) : null;
    setSrc(urlRef.current);
  }, [camera.id]);

  useEffect(() => {
    void refresh();
    return () => {
      if (urlRef.current) URL.revokeObjectURL(urlRef.current);
    };
  }, [refresh]);

  const point = (event: PointerEvent) => {
    const bounds = box.current!.getBoundingClientRect();
    return {
      x: clamp((event.clientX - bounds.left) / bounds.width),
      y: clamp((event.clientY - bounds.top) / bounds.height),
    };
  };
  const onDown = (event: PointerEvent) => {
    event.currentTarget.setPointerCapture(event.pointerId);
    const p = point(event);
    setStart(p);
    setRect({ x1: p.x, y1: p.y, x2: p.x, y2: p.y });
  };
  const onMove = (event: PointerEvent) => {
    if (!start) return;
    const p = point(event);
    setRect({
      x1: Math.min(start.x, p.x),
      y1: Math.min(start.y, p.y),
      x2: Math.max(start.x, p.x),
      y2: Math.max(start.y, p.y),
    });
  };
  const valid = rect && rect.x2 - rect.x1 > 0.03 && rect.y2 - rect.y1 > 0.03;

  const save = (zone: string | null) =>
    run(async () => {
      await api.updateCamera(camera.id, { exit_zone: zone });
      if (zone === null) setRect(null);
      onSaved();
    });

  return (
    <div className="mt-4 space-y-2">
      <h3 className="text-sm font-medium">Exit zone (for theft detection)</h3>
      <p className="text-xs text-text-muted">
        Drag a box over the door or exit. Someone who takes an item and walks into this box raises a possible-theft
        alert. Without a zone, walking out of view at the edge of the picture counts.
      </p>
      <div
        ref={box}
        className="relative aspect-video w-full max-w-xl cursor-crosshair touch-none select-none overflow-hidden rounded-md bg-black"
        onPointerDown={onDown}
        onPointerMove={onMove}
        onPointerUp={() => setStart(null)}
      >
        {src ? (
          <img src={src} alt="Camera view" draggable={false} className="h-full w-full object-contain" />
        ) : (
          <p className="p-4 text-sm text-gray-300">No video right now. Start the camera worker, then press Refresh.</p>
        )}
        {rect && (
          <div
            className="pointer-events-none absolute border-2 border-cyan-400 bg-cyan-400/20"
            style={{
              left: `${rect.x1 * 100}%`,
              top: `${rect.y1 * 100}%`,
              width: `${(rect.x2 - rect.x1) * 100}%`,
              height: `${(rect.y2 - rect.y1) * 100}%`,
            }}
          >
            <span className="bg-cyan-400 px-1 text-xs font-bold text-black">EXIT</span>
          </div>
        )}
      </div>
      {error && <Notice>{error}</Notice>}
      <div className="flex flex-wrap gap-2">
        <Button onClick={() => void refresh()}>Refresh picture</Button>
        <Button
          variant="primary"
          disabled={busy || !valid}
          onClick={() =>
            rect && void save(`${rect.x1.toFixed(4)},${rect.y1.toFixed(4)},${rect.x2.toFixed(4)},${rect.y2.toFixed(4)}`)
          }
        >
          Save exit zone
        </Button>
        <Button disabled={busy || !camera.exit_zone} onClick={() => void save(null)}>
          Clear zone
        </Button>
      </div>
      <p className="text-xs text-text-muted">The detector reads the zone when it starts; restart it after changes.</p>
    </div>
  );
}
