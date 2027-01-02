"use client";
import { useTheme } from "next-themes";
import { statusColor } from "../status-colors";
import type { RunSummary } from "../api";

function formatWhen(value: string | null): string {
  if (!value) return "—";
  return new Date(value).toLocaleString();
}

export function RunsTable({
  runs,
  selectedRunId,
  onSelect,
}: {
  runs: RunSummary[];
  selectedRunId: string | null;
  onSelect: (runId: string | null) => void;
}) {
  const { resolvedTheme } = useTheme();
  const mode = resolvedTheme === "dark" ? "dark" : "light";
  if (runs.length === 0) {
    return (
      <p className="py-8 text-center text-sm text-muted-foreground">
        No runs for this portal yet.
      </p>
    );
  }
  return (
    <div className="overflow-x-auto rounded-lg border">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b bg-muted/50 text-left text-xs text-muted-foreground">
            <th className="px-3 py-2 font-medium">Started</th>
            <th className="px-3 py-2 font-medium">Mode</th>
            <th className="px-3 py-2 font-medium">Status</th>
            <th className="px-3 py-2 text-right font-medium">Pages</th>
            <th className="px-3 py-2 text-right font-medium">Discovered</th>
            <th className="px-3 py-2 text-right font-medium">Enqueued</th>
            <th className="px-3 py-2 text-right font-medium">Failed</th>
            <th className="px-3 py-2 font-medium">Error</th>
          </tr>
        </thead>
        <tbody>
          {runs.map((run) => {
            const selected = run.id === selectedRunId;
            return (
              <tr
                key={run.id}
                aria-selected={selected}
                className={`cursor-pointer border-b last:border-b-0 hover:bg-accent ${selected ? "bg-accent" : ""}`}
                onClick={() => onSelect(selected ? null : run.id)}
              >
                <td className="px-3 py-2 whitespace-nowrap">
                  {formatWhen(run.started_at)}
                </td>
                <td className="px-3 py-2">{run.mode}</td>
                <td className="px-3 py-2">
                  <span className="inline-flex items-center gap-1.5">
                    <span
                      aria-hidden
                      className="h-2 w-2 rounded-full"
                      style={{ background: statusColor(run.status, mode) }}
                    />
                    {run.status}
                  </span>
                </td>
                <td className="px-3 py-2 text-right tabular-nums">
                  {run.pages_crawled}
                </td>
                <td className="px-3 py-2 text-right tabular-nums">
                  {run.listings_discovered}
                </td>
                <td className="px-3 py-2 text-right tabular-nums">
                  {run.listings_enqueued}
                </td>
                <td className="px-3 py-2 text-right tabular-nums">
                  {run.listings_failed}
                </td>
                <td
                  className="max-w-64 truncate px-3 py-2 text-muted-foreground"
                  title={run.error ?? undefined}
                >
                  {run.error ?? "—"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
