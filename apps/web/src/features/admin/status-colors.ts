/**
 * Status → color mapping shared by every dashboard chart, so the same
 * state reads identically across stages. Colors follow the dataviz
 * status convention: green for terminal-success, red for failure,
 * yellow for at-risk, blue for in-flight activity, grays for waiting /
 * deliberately-not-done. Legends always show name + count, so identity
 * is never carried by color alone.
 */

const STATUS_COLORS: Record<string, { light: string; dark: string }> = {
  completed: { light: "#0ca30c", dark: "#0ca30c" },
  done: { light: "#0ca30c", dark: "#0ca30c" },
  active: { light: "#0ca30c", dark: "#0ca30c" },
  failed: { light: "#d03b3b", dark: "#d03b3b" },
  in_progress: { light: "#2a78d6", dark: "#3987e5" },
  running: { light: "#2a78d6", dark: "#3987e5" },
  queued: { light: "#898781", dark: "#898781" },
  pending: { light: "#898781", dark: "#898781" },
  skipped: { light: "#c3c2b7", dark: "#52514e" },
  possibly_inactive: { light: "#fab219", dark: "#fab219" },
  inactive: { light: "#52514e", dark: "#898781" },
};

const FALLBACK_COLOR = { light: "#898781", dark: "#898781" };

/** Fixed display order: healthy → in-flight → waiting → problem states. */
const STATUS_ORDER = [
  "completed",
  "done",
  "active",
  "running",
  "in_progress",
  "queued",
  "pending",
  "skipped",
  "possibly_inactive",
  "inactive",
  "failed",
];

export function statusColor(status: string, mode: "light" | "dark"): string {
  return (STATUS_COLORS[status] ?? FALLBACK_COLOR)[mode];
}

interface StatusSlice {
  status: string;
  count: number;
}

/** Order a `{status: count}` map into stable, non-empty chart slices. */
export function toStatusSlices(counts: Record<string, number>): StatusSlice[] {
  return Object.entries(counts)
    .filter(([, count]) => count > 0)
    .sort(([a], [b]) => {
      const ia = STATUS_ORDER.indexOf(a);
      const ib = STATUS_ORDER.indexOf(b);
      return (
        (ia === -1 ? STATUS_ORDER.length : ia) -
        (ib === -1 ? STATUS_ORDER.length : ib)
      );
    })
    .map(([status, count]) => ({ status, count }));
}
