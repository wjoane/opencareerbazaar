"use client";

import { useCallback } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { me, logout as logoutApi, type MeResponse } from "./api";
import { ApiError } from "@/lib/api-client";

const AUTH_QUERY_KEY = ["auth", "me"] as const;

/**
 * Hook to get the current user, or undefined if not logged in.
 * Treats 401 as "not logged in" without redirecting (apiFetch handles 401 redirect).
 */
export function useCurrentUser() {
  return useQuery({
    queryKey: AUTH_QUERY_KEY,
    queryFn: async () => {
      try {
        return await me();
      } catch (error) {
        // 401 means not signed in; treat as null rather than erroring
        if (error instanceof ApiError && error.status === 401) {
          return null;
        }
        throw error;
      }
    },
    retry: false,
    staleTime: 5 * 60 * 1000, // 5 minutes
  });
}

/**
 * Hook returning a setter for the cached current user.
 *
 * Sign-in and sign-up call it with the user the API just returned, so every
 * consumer of `useCurrentUser` (the header above all) reflects the new session
 * on the next render instead of after a reload.
 */
export function useSetCurrentUser() {
  const queryClient = useQueryClient();
  return useCallback(
    (user: MeResponse | null) => queryClient.setQueryData(AUTH_QUERY_KEY, user),
    [queryClient],
  );
}

/**
 * Hook to log out the current user.
 */
export function useLogout() {
  const setCurrentUser = useSetCurrentUser();
  return useMutation({
    mutationFn: async () => {
      await logoutApi();
    },
    onSuccess: () => {
      // Mark the user signed out without refetching, then land on the public home page
      setCurrentUser(null);
      window.location.href = "/";
    },
  });
}
