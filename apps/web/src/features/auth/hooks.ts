"use client";

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { me, logout as logoutApi } from "./api";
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
 * Hook to log out the current user.
 */
export function useLogout() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      await logoutApi();
    },
    onSuccess: () => {
      // Clear the auth query cache and redirect to home
      queryClient.invalidateQueries({ queryKey: AUTH_QUERY_KEY });
      window.location.href = "/";
    },
  });
}
