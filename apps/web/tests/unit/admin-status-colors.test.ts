import { describe, expect, it } from "vitest";
import { statusColor, toStatusSlices } from "@/features/admin/status-colors";

describe("toStatusSlices", () => {
  it("drops zero counts and orders healthy -> waiting -> failed", () => {
    const slices = toStatusSlices({
      failed: 2,
      queued: 5,
      completed: 10,
      skipped: 0,
      in_progress: 1,
    });
    expect(slices).toEqual([
      { status: "completed", count: 10 },
      { status: "in_progress", count: 1 },
      { status: "queued", count: 5 },
      { status: "failed", count: 2 },
    ]);
  });

  it("puts unknown statuses last instead of dropping them", () => {
    const slices = toStatusSlices({ mystery: 3, done: 1 });
    expect(slices.map((s) => s.status)).toEqual(["done", "mystery"]);
  });

  it("returns an empty list for an empty map", () => {
    expect(toStatusSlices({})).toEqual([]);
  });
});

describe("statusColor", () => {
  it("maps equivalent terminal-success statuses to the same color", () => {
    expect(statusColor("completed", "light")).toBe(
      statusColor("done", "light"),
    );
    expect(statusColor("completed", "light")).toBe(
      statusColor("active", "light"),
    );
  });

  it("keeps failure distinct from success in both modes", () => {
    for (const mode of ["light", "dark"] as const) {
      expect(statusColor("failed", mode)).not.toBe(
        statusColor("completed", mode),
      );
    }
  });

  it("falls back to the waiting gray for unknown statuses", () => {
    expect(statusColor("mystery", "light")).toBe(
      statusColor("queued", "light"),
    );
  });
});
