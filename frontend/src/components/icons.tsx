/** Small line icons drawn on a 24px grid. Decorative: always paired with text or a label. */
const PATHS = {
  shield: "M12 3l7 3v5c0 4.6-3 8.4-7 10-4-1.6-7-5.4-7-10V6l7-3zM8.5 12c2-2.700 5-2.700 7 0-2 2.700-5 2.700-7 0zM12 12h.01",
  grid: "M4 4h7v7H4zM13 4h7v4h-7zM13 11h7v9h-7zM4 14h7v6H4z",
  bell: "M6 10a6 6 0 1112 0c0 4.500 2 6 2 6H4s2-1.500 2-6zM10 20a2.200 2.200 0 004 0",
  users: "M9 11a3.500 3.500 0 100-7 3.500 3.500 0 000 7zM3 20a6 6 0 0112 0M16.500 11.500a3 3 0 000-6M17 14.300A5.500 5.500 0 0121 20",
  camera: "M4 8h3l2-3h6l2 3h3v11H4zM12 17a3.500 3.500 0 100-7 3.500 3.500 0 000 7z",
  video: "M3 6h12v12H3zM15 10.500l6-3.500v10l-6-3.500",
  sliders: "M4 7h9M17 7h3M4 17h3M11 17h9M15 4.500v5M9 14.500v5",
  sun: "M12 16a4 4 0 100-8 4 4 0 000 8zM12 2v2.500M12 19.500V22M2 12h2.500M19.500 12H22M4.900 4.900l1.800 1.800M17.300 17.300l1.800 1.800M19.100 4.900l-1.800 1.800M6.700 17.300l-1.800 1.800",
  moon: "M20 14.500A8 8 0 019.500 4 8 8 0 1020 14.500z",
  logout: "M14 4h5v16h-5M10 8l-4 4 4 4M6 12h9",
  activity: "M3 12h4l3-8 4 16 3-8h4",
  bag: "M5 8h14l-1 12H6zM9 8V6.500a3 3 0 016 0V8",
  home: "M3.500 11L12 4l8.500 7M6 9.500V20h12V9.500M10 20v-5h4v5",
  check: "M5 12.500l4.500 4.500L19 7.500",
  alert: "M12 3.500L22 20H2zM12 10v4.500M12 17.500h.01",
  arrow: "M5 12h14M13 6l6 6-6 6",
  moonstar: "M18 15.500A7.500 7.500 0 018.500 6 7.500 7.500 0 1018 15.500zM17 4v4M15 6h4",
} as const;

export type IconName = keyof typeof PATHS;

export function Icon({ name, className = "size-5" }: { name: IconName; className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.7}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={`shrink-0 ${className}`}
      aria-hidden="true"
    >
      <path d={PATHS[name]} />
    </svg>
  );
}

export function Logo({ className = "size-10" }: { className?: string }) {
  return (
    <span
      className={`inline-flex items-center justify-center rounded-md bg-linear-to-br from-primary to-accent text-primary-contrast shadow-md ${className}`}
    >
      <Icon name="shield" className="size-3/5" />
    </span>
  );
}

const TYPE_ICON: Record<string, { name: IconName; tone: string }> = {
  fall: { name: "activity", tone: "bg-warning-soft text-warning" },
  theft: { name: "bag", tone: "bg-danger-soft text-danger" },
  intrusion: { name: "home", tone: "bg-danger-soft text-danger" },
};

/** The coloured tile that shows what kind of incident something is. */
export function IncidentIcon({ type }: { type: string }) {
  const { name, tone } = TYPE_ICON[type] ?? { name: "alert" as const, tone: "bg-surface-muted text-text-muted" };
  return (
    <span className={`inline-flex size-10 shrink-0 items-center justify-center rounded-md ${tone}`}>
      <Icon name={name} />
    </span>
  );
}
