"use client";
import { useQuery } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { fetchMatchingOverview } from "../api";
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
        <div
          role="alert"
          className="rounded border border-destructive/60 bg-destructive/10 p-4 text-sm"
        >
          Couldn&apos;t load matching data.{" "}
          <Button variant="link" onClick={() => overview.refetch()}>
            Retry
          </Button>
        </div>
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
