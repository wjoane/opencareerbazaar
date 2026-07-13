"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError } from "@/lib/api-client";
import type { ClusterFilters } from "@/features/jobs/api";
import {
  deleteMatchFilter,
  getMatchFilter,
  getMatchStats,
  listMatches,
  putMatchFilter,
  setMatchFeedback,
  type MatchFeedbackValue,
  type MatchListResponse,
} from "./api";

const matchFilterQueryKey = (profileId: string) =>
  ["match-filter", profileId] as const;

const matchesQueryKey = (profileId: string, includeDismissed: boolean) =>
  ["matches", profileId, includeDismissed] as const;

const matchStatsQueryKey = (profileId: string) =>
  ["match-stats", profileId] as const;

/** Score the API assigns for a feedback value, mirrored client-side so the
 * score badge moves during the optimistic window. `null` (clear) is recomputed
 * server-side from the preserved subscores, so it is reconciled on success. */
function optimisticScore(feedback: MatchFeedbackValue | null): string | null {
  if (feedback === "up") return "1.000";
  if (feedback === "down" || feedback === "dismissed") return "0.000";
  return null;
}

/**
 * Applies a feedback change to one cached match list. Dismissing removes the row
 * from a default (non-dismissed) view; every other change updates the row in
 * place. Returns the list unchanged when the cluster is not present.
 */
function applyFeedbackToList(
  list: MatchListResponse,
  clusterId: string,
  feedback: MatchFeedbackValue | null,
  includeDismissed: boolean,
): MatchListResponse {
  const index = list.items.findIndex((item) => item.id === clusterId);
  if (index === -1) return list;

  if (feedback === "dismissed" && !includeDismissed) {
    return {
      ...list,
      total: Math.max(0, list.total - 1),
      items: list.items.filter((item) => item.id !== clusterId),
    };
  }

  const current = list.items[index];
  const nextScore = optimisticScore(feedback);
  const items = [...list.items];
  items[index] = {
    ...current,
    feedback,
    source: feedback ? "feedback" : current.source,
    score: nextScore ?? current.score,
  };
  return { ...list, items };
}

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

/** Lists a profile's scored matches. Dismissed rows are excluded by default. */
export function useMatches(profileId: string, includeDismissed = false) {
  return useQuery({
    queryKey: matchesQueryKey(profileId, includeDismissed),
    queryFn: () => listMatches(profileId, { includeDismissed }),
  });
}

/** Loads the "N scored · M pending" counts for the matches stats banner. */
export function useMatchStats(profileId: string) {
  return useQuery({
    queryKey: matchStatsQueryKey(profileId),
    queryFn: () => getMatchStats(profileId),
  });
}

interface FeedbackVariables {
  clusterId: string;
  feedback: MatchFeedbackValue | null;
}

/**
 * Records 👍/👎/dismiss (or clears) feedback on a match with an optimistic cache
 * update and rollback. Every cached matches list for the profile is patched up
 * front; on error the pre-mutation snapshot is restored; on success the row is
 * reconciled with the authoritative score/source the API recomputed (notably
 * the recomputed overall when feedback is cleared).
 */
export function useMatchFeedback(profileId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ clusterId, feedback }: FeedbackVariables) =>
      setMatchFeedback(profileId, clusterId, feedback),
    onMutate: async ({ clusterId, feedback }) => {
      await queryClient.cancelQueries({ queryKey: ["matches", profileId] });
      const snapshot = queryClient.getQueriesData<MatchListResponse>({
        queryKey: ["matches", profileId],
      });
      for (const [key, list] of snapshot) {
        if (!list) continue;
        const includeDismissed = key[2] === true;
        queryClient.setQueryData(
          key,
          applyFeedbackToList(list, clusterId, feedback, includeDismissed),
        );
      }
      return { snapshot };
    },
    onError: (_error, _variables, context) => {
      for (const [key, list] of context?.snapshot ?? []) {
        queryClient.setQueryData(key, list);
      }
    },
    onSuccess: (response) => {
      const lists = queryClient.getQueriesData<MatchListResponse>({
        queryKey: ["matches", profileId],
      });
      for (const [key, list] of lists) {
        if (!list) continue;
        const items = list.items.map((item) =>
          item.id === response.cluster_id
            ? {
                ...item,
                score: response.score,
                source: response.source,
                feedback: response.feedback,
              }
            : item,
        );
        queryClient.setQueryData(key, { ...list, items });
      }
      void queryClient.invalidateQueries({
        queryKey: matchStatsQueryKey(profileId),
      });
    },
  });
}
