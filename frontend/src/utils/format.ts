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

export const STATUS_LABEL: Record<IncidentStatus, string> = {
  open: "Open",
  acknowledged: "Acknowledged",
  resolved: "Resolved",
  false_alarm: "False alarm",
};

const TYPE_LABEL: Record<string, string> = {
  fall: "Fall",
  theft: "Possible theft",
};

export function typeLabel(type: string): string {
  return TYPE_LABEL[type] ?? type;
}

export function personLabel(name: string | null): string {
  return name ? `${name} (face match, not verified)` : "Unknown person";
}
