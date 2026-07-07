import { apiFetch } from "@/lib/api-client";

interface PipelineSummary {
  listing_statuses: Record<string, number>;
  run_statuses: Record<string, number>;
  scrape_statuses: Record<string, number>;
  normalizer_statuses: Record<string, number>;
  dedup_statuses: Record<string, number>;
  enhancer_statuses: Record<string, number>;
}

interface PortalSummary {
  id: string;
  portal_id: string;
  name: string;
  enabled: boolean;
  last_run_status: string | null;
  last_run_started_at: string | null;
}

export interface RunSummary {
  id: string;
  mode: string;
  status: string;
  started_at: string;
  completed_at: string | null;
  error: string | null;
  listings_discovered: number;
  listings_scraped: number;
  listings_partial: number;
  listings_failed: number;
  listings_enqueued: number;
  pages_crawled: number;
}

export interface PageStat {
  index: number | null;
  url: string | null;
  listings_new: number;
  fetched_at: string | null;
}

export function fetchPipelineSummary(
  filters: { portalUid?: string; runUid?: string } = {},
): Promise<PipelineSummary> {
  const params = new URLSearchParams();
  if (filters.portalUid) params.set("portal_uid", filters.portalUid);
  if (filters.runUid) params.set("run_uid", filters.runUid);
  const query = params.toString();
  return apiFetch<PipelineSummary>(`/api/v1/admin/pipeline/summary${query ? `?${query}` : ""}`);
}

export function fetchPortals(): Promise<{ portals: PortalSummary[] }> {
  return apiFetch<{ portals: PortalSummary[] }>("/api/v1/admin/portals");
}

export function fetchRuns(portalUid: string): Promise<{ runs: RunSummary[] }> {
  return apiFetch<{ runs: RunSummary[] }>(`/api/v1/admin/portals/${portalUid}/runs`);
}

export function fetchRunPages(
  runUid: string,
): Promise<{ run_id: string; pages: PageStat[] }> {
  return apiFetch<{ run_id: string; pages: PageStat[] }>(
    `/api/v1/admin/runs/${runUid}/pages`,
  );
}
