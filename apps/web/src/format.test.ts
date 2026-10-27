import { describe, expect, it } from "vitest";
import { parseTime, personLabel, timeAgo } from "./format";

describe("parseTime", () => {
  it("treats timestamps without a zone as UTC", () => {
    expect(parseTime("2026-05-01T09:30:00").toISOString()).toBe("2026-05-01T09:30:00.000Z");
  });

  it("keeps explicit zones", () => {
    expect(parseTime("2026-05-01T09:30:00Z").toISOString()).toBe("2026-05-01T09:30:00.000Z");
    expect(parseTime("2026-05-01T11:30:00+02:00").toISOString()).toBe("2026-05-01T09:30:00.000Z");
  });
});

describe("timeAgo", () => {
  const now = Date.parse("2026-05-01T10:00:00Z");
  it("uses the largest sensible unit", () => {
    expect(timeAgo("2026-05-01T09:59:30Z", now)).toBe("30s ago");
    expect(timeAgo("2026-05-01T09:55:00Z", now)).toBe("5 min ago");
    expect(timeAgo("2026-05-01T07:00:00Z", now)).toBe("3 h ago");
    expect(timeAgo("2026-04-29T10:00:00Z", now)).toBe("2 d ago");
  });

  it("never goes negative for clock skew", () => {
    expect(timeAgo("2026-05-01T10:00:05Z", now)).toBe("0s ago");
  });
});

describe("personLabel", () => {
  it("marks names as unverified and defaults to unknown", () => {
    expect(personLabel(null)).toBe("Unknown person");
    expect(personLabel("Asha")).toBe("Asha (face match, not verified)");
  });
});
