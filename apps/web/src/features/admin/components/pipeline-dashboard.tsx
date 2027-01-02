"use client";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  fetchPipelineSummary,
  fetchPortals,
  fetchRunPages,
  fetchRuns,
} from "../api";
import { LoadError } from "./load-error";
import { PagesPanel } from "./pages-panel";
import { RunsTable } from "./runs-table";
import { StatusDonut } from "./status-donut";

const POLL_MS = 10_000;
const ALL_PORTALS = "__all__";

export function PipelineDashboard() {
  const [portalUid, setPortalUid] = useState<string | null>(null);
  const [runUid, setRunUid] = useState<string | null>(null);

  const portals = useQuery({
    queryKey: ["admin", "portals"],
    queryFn: () => fetchPortals(),
    refetchInterval: POLL_MS,
  });
  const summary = useQuery({
    queryKey: ["admin", "summary", portalUid, runUid],
    queryFn: () =>
      fetchPipelineSummary({
        portalUid: portalUid ?? undefined,
        runUid: runUid ?? undefined,
      }),
    refetchInterval: POLL_MS,
  });
  const runs = useQuery({
    queryKey: ["admin", "runs", portalUid],
    queryFn: () => fetchRuns(portalUid as string),
    enabled: portalUid !== null,
    refetchInterval: POLL_MS,
  });
  const pages = useQuery({
    queryKey: ["admin", "pages", runUid],
    queryFn: () => fetchRunPages(runUid as string),
    enabled: runUid !== null,
    refetchInterval: POLL_MS,
  });

  const firstError = [portals, summary, runs, pages].find(
    (q) => q.isError,
  )?.error;

  const selectPortal = (value: string) => {
    setPortalUid(value === ALL_PORTALS ? null : value);
    setRunUid(null);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        <Select value={portalUid ?? ALL_PORTALS} onValueChange={selectPortal}>
          <SelectTrigger className="w-56" aria-label="Portal filter">
            <SelectValue placeholder="All portals" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL_PORTALS}>All portals</SelectItem>
            {(portals.data?.portals ?? []).map((portal) => (
              <SelectItem key={portal.id} value={portal.id}>
                {portal.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {portalUid && (
          <Select
            value={runUid ?? ""}
            onValueChange={(value) => setRunUid(value || null)}
          >
            <SelectTrigger className="w-72" aria-label="Run filter">
              <SelectValue placeholder="All runs" />
            </SelectTrigger>
            <SelectContent>
              {(runs.data?.runs ?? []).map((run) => (
                <SelectItem key={run.id} value={run.id}>
                  {new Date(run.started_at).toLocaleString()} · {run.mode} ·{" "}
                  {run.status}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
        {(portalUid || runUid) && (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => selectPortal(ALL_PORTALS)}
          >
            Clear filters
          </Button>
        )}
        <span className="ml-auto text-xs text-muted-foreground">
          Auto-refreshes every {POLL_MS / 1000}s
        </span>
      </div>

      {firstError ? (
        <LoadError
          error={firstError}
          subject="pipeline"
          onRetry={() => void summary.refetch()}
        />
      ) : null}

      {summary.data && (
        <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
          <StatusDonut
            title="Discovery · listings"
            counts={summary.data.listing_statuses}
          />
          <StatusDonut
            title="Discovery · runs"
            counts={summary.data.run_statuses}
          />
          <StatusDonut title="Scraping" counts={summary.data.scrape_statuses} />
          <StatusDonut
            title="Normalization"
            counts={summary.data.normalizer_statuses}
          />
          <StatusDonut
            title="Deduplication"
            counts={summary.data.dedup_statuses}
          />
          <StatusDonut
            title="Enhancement"
            counts={summary.data.enhancer_statuses}
          />
        </div>
      )}

      {portalUid && runs.data && (
        <section className="space-y-3">
          <h2 className="text-base font-semibold">Runs</h2>
          <RunsTable
            runs={runs.data.runs}
            selectedRunId={runUid}
            onSelect={setRunUid}
          />
        </section>
      )}

      {runUid && pages.data && (
        <section className="space-y-3">
          <h2 className="text-base font-semibold">Pages</h2>
          <PagesPanel pages={pages.data.pages} />
        </section>
      )}
    </div>
  );
}
