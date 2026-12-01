import type { IncidentStatus } from "../services/api";

/** The API sometimes returns UTC timestamps without a zone suffix; treat those as UTC. */
export function parseTime(value: string): Date {
  const hasZone = /(?:Z|[+-]\d{2}:?\d{2})$/.test(value);
  return new Date(hasZone ? value : `${value}Z`);
}

export function formatTime(value: string | null): string {
  if (!value) return "-";
  return parseTime(value).toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "medium",
  });
}

export function timeAgo(value: string, now = Date.now()): string {
  const seconds = Math.max(0, Math.round((now - parseTime(value).getTime()) / 1000));
  if (seconds < 60) return `${seconds}s ago`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  return `${Math.floor(hours / 24)} d ago`;
}

/** An exact, readable length of time: "0.84 s", "42.3 s", "11 min 05 s", "1 h 02 min 07 s". */
export function formatDuration(seconds: number): string {
  const value = Math.max(0, seconds);
  if (value < 10) return `${value.toFixed(2)} s`;
  if (value < 59.95) return `${value.toFixed(1)} s`;
  const whole = Math.round(value);
  const two = (n: number) => String(n).padStart(2, "0");
  const h = Math.floor(whole / 3600);
  const m = Math.floor((whole % 3600) / 60);
  const s = whole % 60;
  return h ? `${h} h ${two(m)} min ${two(s)} s` : `${m} min ${two(s)} s`;
}

/** Seconds from one API timestamp to another (or to `now`). */
export function secondsBetween(from: string, to: string | null, now = Date.now()): number {
  const end = to ? parseTime(to).getTime() : now;
  return Math.max(0, (end - parseTime(from).getTime()) / 1000);
}

export const STATUS_LABEL: Record<IncidentStatus, string> = {
  open: "Open",
  acknowledged: "Acknowledged",
  resolved: "Resolved",
  false_alarm: "False alarm",
};

const TYPE_LABEL: Record<string, string> = {
  fall: "Fall",
  theft: "Possible theft",
  intrusion: "Intruder leaving with items",
};

export function typeLabel(type: string): string {
  return TYPE_LABEL[type] ?? type;
}

export function personLabel(name: string | null): string {
  return name ? `${name} (face match, not verified)` : "Unknown person";
}
