"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError } from "@/lib/api-client";
import type { ClusterFilters } from "@/features/jobs/api";
import { deleteMatchFilter, getMatchFilter, putMatchFilter } from "./api";

const matchFilterQueryKey = (profileId: string) =>
  ["match-filter", profileId] as const;

/**
 * Loads the persisted match filter for a profile.
 * A 404 means "no filter saved yet" and resolves to null rather than erroring.
 */
export function useMatchFilter(profileId: string, enabled = true) {
  return useQuery({
    queryKey: matchFilterQueryKey(profileId),
    queryFn: async () => {
      try {
        return await getMatchFilter(profileId);
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) {
          return null;
        }
        throw error;
      }
    },
    enabled,
  });
}

export function usePutMatchFilter(profileId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (filters: ClusterFilters) => putMatchFilter(profileId, filters),
    onSuccess: (response) => {
      queryClient.setQueryData(matchFilterQueryKey(profileId), response);
    },
  });
}

export function useDeleteMatchFilter(profileId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => deleteMatchFilter(profileId),
    onSuccess: () => {
      queryClient.setQueryData(matchFilterQueryKey(profileId), null);
    },
  });
}
