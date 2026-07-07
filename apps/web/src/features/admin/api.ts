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

function adminFetch<T>(path: string, token: string): Promise<T> {
  return apiFetch<T>(path, { headers: { "X-Admin-Token": token } });
}

export function fetchPipelineSummary(
  token: string,
  filters: { portalUid?: string; runUid?: string } = {},
): Promise<PipelineSummary> {
  const params = new URLSearchParams();
  if (filters.portalUid) params.set("portal_uid", filters.portalUid);
  if (filters.runUid) params.set("run_uid", filters.runUid);
  const query = params.toString();
  return adminFetch(`/api/v1/admin/pipeline/summary${query ? `?${query}` : ""}`, token);
}

export function fetchPortals(token: string): Promise<{ portals: PortalSummary[] }> {
  return adminFetch("/api/v1/admin/portals", token);
}

export function fetchRuns(token: string, portalUid: string): Promise<{ runs: RunSummary[] }> {
  return adminFetch(`/api/v1/admin/portals/${portalUid}/runs`, token);
}

export function fetchRunPages(
  token: string,
  runUid: string,
): Promise<{ run_id: string; pages: PageStat[] }> {
  return adminFetch(`/api/v1/admin/runs/${runUid}/pages`, token);
}
