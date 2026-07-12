import { apiFetch } from "@/lib/api-client";
import type { ClusterFilters } from "@/features/jobs/api";

export interface MatchFilterResponse {
  profile_id: string;
  filters: ClusterFilters;
  updated_at: string;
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
