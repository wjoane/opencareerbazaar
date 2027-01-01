"use client";

import {
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";
import { useEffect, useRef } from "react";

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

const matchesQueryKey = (
  profileId: string,
  includeDismissed: boolean,
  page: number,
) => ["matches", profileId, includeDismissed, page] as const;

export const MATCHES_PAGE_SIZE = 100;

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

/** A changed filter changes which jobs are pending and which matches are listed. */
function invalidateMatches(queryClient: QueryClient, profileId: string) {
  void queryClient.invalidateQueries({
    queryKey: matchStatsQueryKey(profileId),
  });
  void queryClient.invalidateQueries({ queryKey: ["matches", profileId] });
}

export function usePutMatchFilter(profileId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (filters: ClusterFilters) => putMatchFilter(profileId, filters),
    onSuccess: (response) => {
      queryClient.setQueryData(matchFilterQueryKey(profileId), response);
      invalidateMatches(queryClient, profileId);
    },
  });
}

export function useDeleteMatchFilter(profileId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => deleteMatchFilter(profileId),
    onSuccess: () => {
      queryClient.setQueryData(matchFilterQueryKey(profileId), null);
      invalidateMatches(queryClient, profileId);
    },
  });
}

/** Lists one page (counted from 1) of a profile's scored matches. */
export function useMatches(
  profileId: string,
  includeDismissed: boolean,
  page: number,
) {
  return useQuery({
    queryKey: matchesQueryKey(profileId, includeDismissed, page),
    queryFn: () =>
      listMatches(profileId, {
        includeDismissed,
        limit: MATCHES_PAGE_SIZE,
        offset: (page - 1) * MATCHES_PAGE_SIZE,
      }),
  });
}

const STATS_POLL_MS = 5_000;

/**
 * Loads the scored and pending counts, polling while jobs are pending. Reloads
 * the match lists whenever the scored count has changed.
 */
export function useMatchStats(profileId: string) {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: matchStatsQueryKey(profileId),
    queryFn: () => getMatchStats(profileId),
    refetchInterval: ({ state }) =>
      state.data?.pending ? STATS_POLL_MS : false,
  });

  const scored = query.data?.scored;
  const lastScored = useRef(scored);
  useEffect(() => {
    if (lastScored.current !== undefined && lastScored.current !== scored) {
      void queryClient.invalidateQueries({ queryKey: ["matches", profileId] });
    }
    lastScored.current = scored;
  }, [profileId, queryClient, scored]);

  return query;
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
      // Rows enter and leave lists that are not on screen: reload those when shown.
      void queryClient.invalidateQueries({
        queryKey: ["matches", profileId],
        refetchType: "none",
      });
      // A dismissed row leaves room for the next page's first match.
      if (response.feedback === "dismissed") {
        void queryClient.invalidateQueries({
          queryKey: ["matches", profileId, false],
        });
      }
      void queryClient.invalidateQueries({
        queryKey: matchStatsQueryKey(profileId),
      });
    },
  });
}
