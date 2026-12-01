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

type ZoneField = "exit_zone" | "checkout_zone";

const ZONES: Record<ZoneField, { title: string; help: string; label: string; box: string; tag: string }> = {
  exit_zone: {
    title: "Exit zone",
    help: "Drag a box over the door or exit. Shop: someone with unpaid goods walking into it is flagged. Home: an unknown person walking into it with things raises an intruder alert.",
    label: "EXIT",
    box: "border-cyan-400 bg-cyan-400/20",
    tag: "bg-cyan-400",
  },
  checkout_zone: {
    title: "Checkout zone",
    help: "Drag a box over the checkout / payment area. Anyone who stands here counts as having paid, so they are not flagged afterwards. Needed (with the exit zone) to catch people leaving a trolley full without paying.",
    label: "CHECKOUT",
    box: "border-emerald-400 bg-emerald-400/20",
    tag: "bg-emerald-400",
  },
};

/** Drag a rectangle over the live picture to mark the exit or checkout area. */
export default function ExitZoneEditor({
  camera,
  onSaved,
  field = "exit_zone",
}: {
  camera: Camera;
  onSaved: () => void;
  field?: ZoneField;
}) {
  const zone = ZONES[field];
  const [src, setSrc] = useState<string | null>(null);
  const [rect, setRect] = useState<Rect | null>(parseZone(camera[field]));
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

  const save = (value: string | null) =>
    run(async () => {
      await api.updateCamera(camera.id, { [field]: value });
      if (value === null) setRect(null);
      onSaved();
    });

  return (
    <div className="mt-4 space-y-2">
      <h3 className="text-sm font-medium">{zone.title} (for theft detection)</h3>
      <p className="text-xs text-text-muted">{zone.help}</p>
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
            className={`pointer-events-none absolute border-2 ${zone.box}`}
            style={{
              left: `${rect.x1 * 100}%`,
              top: `${rect.y1 * 100}%`,
              width: `${(rect.x2 - rect.x1) * 100}%`,
              height: `${(rect.y2 - rect.y1) * 100}%`,
            }}
          >
            <span className={`${zone.tag} px-1 text-xs font-bold text-black`}>{zone.label}</span>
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
          Save {zone.title.toLowerCase()}
        </Button>
        <Button disabled={busy || !camera[field]} onClick={() => void save(null)}>
          Clear zone
        </Button>
      </div>
      <p className="text-xs text-text-muted">The detector reads the zone when it starts; restart it after changes.</p>
    </div>
  );
}
