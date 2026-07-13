import { apiFetch } from "@/lib/api-client";
import type { ClusterFilters, ClusterSummary } from "@/features/jobs/api";

interface MatchFilterResponse {
  profile_id: string;
  filters: ClusterFilters;
  updated_at: string;
}

export type MatchSource = "llm" | "model" | "feedback";
export type MatchFeedbackValue = "up" | "down" | "dismissed";

export const SUBSCORE_DIMENSIONS = [
  "skills",
  "experience",
  "languages",
  "location_remote",
  "education",
  "salary_fit",
] as const;

export type SubscoreDimension = (typeof SUBSCORE_DIMENSIONS)[number];

export type MatchSubscores = Partial<Record<SubscoreDimension, number | null>>;

/**
 * A scored cluster: every {@link ClusterSummary} field plus the persisted match
 * score. `score` is a `NUMERIC(4,3)` serialized by the API as a decimal string
 * (e.g. `"0.800"`), so it is typed as `string` and parsed with `Number()` only
 * at the render edge.
 */
export interface MatchItem extends ClusterSummary {
  score: string;
  subscores: MatchSubscores | null;
  rationale: string | null;
  source: MatchSource;
  feedback: MatchFeedbackValue | null;
  scored_at: string;
}

export interface MatchListResponse {
  total: number;
  limit: number;
  offset: number;
  threshold: number;
  items: MatchItem[];
}

interface MatchStatsResponse {
  scored: number;
  pending: number;
  failed: number;
  by_source: Record<string, number>;
}

interface MatchFeedbackResponse {
  profile_id: string;
  cluster_id: string;
  score: string;
  source: MatchSource;
  feedback: MatchFeedbackValue | null;
  feedback_at: string | null;
  scored_at: string;
}

interface ListMatchesParams {
  includeDismissed?: boolean;
  limit?: number;
  offset?: number;
}

export function listMatches(
  profileId: string,
  { includeDismissed = false, limit = 100, offset = 0 }: ListMatchesParams = {},
): Promise<MatchListResponse> {
  const query = new URLSearchParams({
    include_dismissed: String(includeDismissed),
    limit: String(limit),
    offset: String(offset),
  });
  return apiFetch(`/api/v1/profiles/${profileId}/matches?${query.toString()}`);
}

export function getMatchStats(profileId: string): Promise<MatchStatsResponse> {
  return apiFetch(`/api/v1/profiles/${profileId}/matches/stats`);
}

export function setMatchFeedback(
  profileId: string,
  clusterId: string,
  feedback: MatchFeedbackValue | null,
): Promise<MatchFeedbackResponse> {
  return apiFetch(
    `/api/v1/profiles/${profileId}/matches/${clusterId}/feedback`,
    {
      method: "POST",
      body: JSON.stringify({ feedback }),
    },
  );
}

export function getMatchFilter(profileId: string): Promise<MatchFilterResponse> {
  return apiFetch(`/api/v1/profiles/${profileId}/match-filter`);
}

export function putMatchFilter(
  profileId: string,
  filters: ClusterFilters,
): Promise<MatchFilterResponse> {
  return apiFetch(`/api/v1/profiles/${profileId}/match-filter`, {
    method: "PUT",
    body: JSON.stringify(filters),
  });
}

export function deleteMatchFilter(profileId: string): Promise<void> {
  return apiFetch(`/api/v1/profiles/${profileId}/match-filter`, {
    method: "DELETE",
  });
}
