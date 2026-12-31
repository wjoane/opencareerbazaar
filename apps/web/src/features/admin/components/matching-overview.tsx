"use client";
import { useQuery } from "@tanstack/react-query";
import { fetchMatchingOverview } from "../api";
import { LoadError } from "./load-error";
import { MatchingTable } from "./matching-table";

const POLL_MS = 10_000;

/**
 * Matching-loop health at a glance: one polled table of per-profile label
 * supply, outbox depth, active model, pending drift, and last trickle.
 */
export function MatchingOverview() {
  const overview = useQuery({
    queryKey: ["admin", "matching-overview"],
    queryFn: () => fetchMatchingOverview(),
    refetchInterval: POLL_MS,
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        <span className="ml-auto text-xs text-muted-foreground">
          Auto-refreshes every {POLL_MS / 1000}s
        </span>
      </div>

      {overview.isError ? (
        <LoadError
          error={overview.error}
          subject="matching"
          onRetry={() => void overview.refetch()}
        />
      ) : null}

      {overview.data && (
        <MatchingTable
          profiles={overview.data.profiles}
          driftMinLabels={overview.data.drift_min_labels}
        />
      )}
    </div>
  );
}
